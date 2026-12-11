"""`http` adaptörü: TP → Agent Probe çağrıları (ap-guard-v1, ap-eval-v1).

- Süreç başına tekil, iş parçacığı güvenli, token önbellekli (`istemci()`; §5.4).
- Kimlik: VM servis hesabının Google ID token'ı (`aud = kurulum.audience`, vars. `agent-probe`),
  başlıklar `X-Aiprobe-Project` (gönderilen kaydın pid'i) ve `X-Aiprobe-Org` (Home `org.oid`).
- Her istek gövdesi `GuardClient.prepare()` çıktısıdır; ham içerik bu modülden geçmez.
- Hata sınıfları (§5.4 fail-mode):
  - `ApYapilandirmaHatasi`: `401`, `403 cross_org`, eksik org/adres → portal durum satırı +
    `agent_probe.guard_dusus` denetim olayı (çağıran yazar).
  - `ApYarisi`: `403 consent_missing|not_installed` → yapılandırma hatası DEĞİL; çağıran config'i
    yeniler, o çağrı için `tp` kipine düşer, denetim olayı yazmaz.
  - `ApErisilemez`: zaman aşımı, bağlantı, `5xx`, `429` → fail-mode matrisi (gözlemde iş sürer,
    korumada fail-defer). Kota kaynaklı `degraded` yanıt erişilemezlik sayılmaz.
- `ApKaliciIstekHatasi` (`ApYapilandirmaHatasi` alt sınıfı): `400/409/413/422`, `403 cross_project`
  — isteğin kendisi kalıcı olarak reddedildi; outbox bu satırları `rejected` yazar (kuyruk
  tıkanmaz). `ApUcYok`: `404` — uç bu AP sürümünde yok; outbox o türü bekletir, diğerlerini sürer.
- Zaman aşımı kanal bütçesinden türer: istekte `budget_ms` varsa istemci `budget_ms + AG_PAYI_S`
  bekler (toplu girdi 15 sn → 17 sn; asistan 1,2 sn → 1,5 sn). AP bütçe aşımında
  `200 + degraded` döner.
- Devre kesici (proje başına) erişilemezlikte sayar: bağlantı hatası/bağlantı zaman aşımı, servis
  kimliği alınamaması, `5xx`, Guard ucunda `401`/`404` (SRE-E4: Guard bağlanmamış; ayrıca Home
  bildirimi) ve **bütçeli çağrıda okuma zaman aşımı** (kod-tur2 Ö1: AP sözleşmesi bütçe aşımında
  `200 + degraded` döner; istemci `budget_ms + ağ payı` kadar bekleyip yanıt alamadıysa AP
  takılmıştır, "yavaş ama sağlıklı" değildir). Art arda 3 sayım → 60 sn çağrı yapılmaz
  (`ApErisilemez`). Bütçesiz çağrılarda (`events`, `feed`, skor, case denetimi) okuma zaman aşımı
  ayrı "yavaşlık" sayacına gider: art arda `YAVAS_ESIGI` (5) → devre 60 sn açılır. `429` ve check
  ucunda `409 policy_publishing` (kısa süreli; K1) erişilemez sayılır ama devreyi saymaz.
- `403 cross_org` / `invalid_caller` ve SA uyuşmazlığı (`sa_mismatch`) kalıcı yanlış
  yapılandırmadır (kod-tur3 T3-Ö4): Home bildirimi (`tp.ap_guard.misconfigured`) yazılır, devre
  sayar; devre bu nedenle açıkken çağıran `ApErisilemez` değil `ApYapilandirmaHatasi` (aynı kod)
  alır — koruma modunda gereksinim girdisi `defer_then_open` ile açık geçmez.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

import httpx

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.vendor.ap_contracts import evaluation as ev
from tp_core.vendor.ap_contracts import guard as wire

log = logging.getLogger(__name__)

ZAMAN_ASIMI_S: Final = 5.0
CASE_AUDIT_ZAMAN_ASIMI_S: Final = 600.0  # AP-S: Opus + effort high denetimi uzun sürer
AG_PAYI_S: Final = 2.0  # budget_ms üstüne ağ/serileştirme payı
DEVRE_ESIGI: Final = 3
YAVAS_ESIGI: Final = 5  # bütçesiz çağrıda art arda okuma zaman aşımı (Ö1)
DEVRE_SURESI_S: Final = 60.0
YARIS_KODLARI: Final = frozenset({"consent_missing", "not_installed"})
# Kalıcı yanlış yapılandırma (kod-tur3 T3-Ö4): TP SA ↔ org bağı tutmuyor. Home bildirimi gider,
# devre sayar; koruma modunda gereksinim girdisi `defer_then_open` ile açık geçmez.
YANLIS_YAPILANDIRMA_KODLARI: Final = frozenset({"cross_org", "invalid_caller", "sa_mismatch"})


class ApHatasi(Exception):
    def __init__(self, mesaj: str, *, durum: int | None = None, kod: str | None = None) -> None:
        super().__init__(mesaj)
        self.durum = durum
        self.kod = kod


class ApYapilandirmaHatasi(ApHatasi):
    """401 / 403 cross_org / eksik org ya da adres."""


class ApKaliciIstekHatasi(ApYapilandirmaHatasi):
    """400/409/413/422 ya da 403 cross_project: istek kalıcı olarak reddedildi (yeniden
    denenmez)."""


class ApUcYok(ApYapilandirmaHatasi):
    """404: uç bu AP sürümünde yok (ör. ap-eval-v1 1.1 öncesi `delete-content`)."""


KALICI_DURUMLAR: Final = frozenset({400, 409, 413, 422})


def zaman_asimi(budget_ms: int | None, varsayilan: float = ZAMAN_ASIMI_S) -> float:
    """Kanal bütçesiyle uyumlu istemci zaman aşımı (`budget_ms + AG_PAYI_S`)."""
    if budget_ms and budget_ms > 0:
        b = budget_ms / 1000.0
        return b + min(AG_PAYI_S, max(0.3, b * 0.25))
    return varsayilan


class ApYarisi(ApHatasi):
    """403 consent_missing | not_installed (kurulum/onay yarışı)."""


class ApErisilemez(ApHatasi):
    """Zaman aşımı, bağlantı hatası, 5xx, 429, devre açık."""


class ApSozlesmeHatasi(ApHatasi):
    """Yanıt sözleşmeye uymuyor (şema). Erişilemezlik gibi ele alınır."""


@dataclass
class _Devre:
    hata: int = 0
    yavas: int = 0
    acik_until: float = 0.0
    neden: str | None = None  # devreyi açan son hata yanlış yapılandırmaysa kodu (T3-Ö4)


TokenSaglayici = Callable[[str], str]


def _varsayilan_bildirim(pid: str) -> None:
    from tp_core.integrations.agent_probe.guard import bildirim

    bildirim.devre_acildi(pid)


def _varsayilan_yapilandirma_bildirimi(pid: str, durum: int, kod: str | None) -> None:
    from tp_core.integrations.agent_probe.guard import bildirim

    bildirim.yapilandirma_hatasi(pid, durum, kod)


def _varsayilan_token(audience: str) -> str:
    from tp_core.auth import aiprobe

    return aiprobe.token_saglayici()(audience)


class HttpAgentProbe:
    """AP HTTP istemcisi (port yöntemlerinin `http` kipindeki ağ ayağı)."""

    def __init__(
        self,
        *,
        token: TokenSaglayici | None = None,
        transport: httpx.BaseTransport | None = None,
        saat: Callable[[], float] = time.monotonic,
        zaman_asimi_s: float = ZAMAN_ASIMI_S,
        devre_acildi: Callable[[str], None] | None = None,
        yapilandirma_bildirimi: Callable[[str, int, str | None], None] | None = None,
    ) -> None:
        self._token = token or _varsayilan_token
        # Guard ucunda 401/404 (SRE-E4): Home bildirimi (`bildirim.yapilandirma_hatasi`, dedupe).
        self._yapilandirma = (
            yapilandirma_bildirimi
            if yapilandirma_bildirimi is not None
            else _varsayilan_yapilandirma_bildirimi
        )
        # Devre açılınca (proje başına) çağrılır: Home bildirim merkezi (`bildirim.devre_acildi`).
        self._devre_acildi = devre_acildi if devre_acildi is not None else _varsayilan_bildirim
        self._client = httpx.Client(
            transport=transport, timeout=zaman_asimi_s, follow_redirects=False
        )
        self._saat = saat
        self._kilit = threading.Lock()
        self._devreler: dict[str, _Devre] = {}
        self._sa_uyari: set[tuple[str, str]] = set()

    # ------------------------------------------------------------ devre kesici

    def devre_acik(self, pid: str) -> bool:
        with self._kilit:
            d = self._devreler.get(pid)
            return bool(d and d.acik_until > self._saat())

    def _basari(self, pid: str) -> None:
        with self._kilit:
            self._devreler.pop(pid, None)

    def _yanlis_yapilandirma(self, pid: str) -> str | None:
        """Devre açık ve onu açan son hata yanlış yapılandırmaysa kodu (yoksa None)."""
        with self._kilit:
            d = self._devreler.get(pid)
            if d and d.acik_until > self._saat():
                return d.neden
            return None

    def _hata(self, pid: str, *, yavas: bool = False, neden: str | None = None) -> bool:
        """Hata sayar; devre bu hatayla açıldıysa True (çağıran bildirim yazabilir).
        `yavas=True`: bütçesiz çağrıda okuma zaman aşımı (ayrı sayaç, eşik `YAVAS_ESIGI`).
        `neden`: yanlış yapılandırma kodu (devre açıkken çağıran `ApYapilandirmaHatasi` alır)."""
        with self._kilit:
            d = self._devreler.setdefault(pid, _Devre())
            if d.acik_until <= self._saat():
                d.neden = neden
            if yavas:
                d.yavas += 1
            else:
                d.hata += 1
            if (d.hata >= DEVRE_ESIGI or d.yavas >= YAVAS_ESIGI) and d.acik_until <= self._saat():
                d.acik_until = self._saat() + DEVRE_SURESI_S
                d.hata = 0
                d.yavas = 0
                acildi = True
            else:
                acildi = False
        if acildi:
            try:
                self._devre_acildi(pid)
            except Exception:  # bildirim hatası çağrıyı etkilemez
                log.warning("devre bildirimi yazılamadı (proje %s)", pid)
        return acildi

    def _sa_uyumu(self, ap: ApKurulum, token: str) -> bool:
        """CONTRACT v1.10 (1): TP'nin token e-postası Home `installs.tp.service_account` ile
        (küçük harf) birebir aynı olmalı; değilse AP `403 cross_org` döner. Uyuşmazlık
        (proje × SA) bir kez error log + `agent_probe.guard_dusus` (kod `sa_mismatch`) + Home
        bildirimi (`tp.ap_guard.misconfigured`, T3-Ö4) olarak görünür kılınır; istek yine
        gönderilir (karar AP'nindir). Uyuşmazlık varsa True (her çağrıda)."""
        if not ap.tp_sa:
            return False
        email = _token_email(token)
        if email is None or email == ap.tp_sa:
            return False
        anahtar = (ap.pid, email)
        with self._kilit:
            if anahtar in self._sa_uyari:
                return True
            self._sa_uyari.add(anahtar)
        try:
            self._yapilandirma(ap.pid, 403, "sa_mismatch")
        except Exception:
            log.warning("yapılandırma bildirimi yazılamadı (proje %s)", ap.pid)
        log.error(
            "TP servis hesabı Home installs.tp.service_account ile uyuşmuyor (proje %s): AP "
            "403 cross_org dönecek",
            ap.pid,
        )
        try:
            from tp_core.integrations.agent_probe.ap_kurulum import _denetim_sinyali

            _denetim_sinyali(
                ap.pid, "agent_probe.guard_dusus", {"kanal": "kimlik", "kod": "sa_mismatch"}
            )
        except Exception:
            log.debug("sa_mismatch denetimi yazılamadı")
        return True

    # ------------------------------------------------------------ çekirdek istek

    def _istek(
        self,
        ap: ApKurulum,
        yontem: str,
        yol: str,
        *,
        govde: Mapping[str, Any] | None = None,
        params: Mapping[str, str] | None = None,
        zaman_asimi_s: float | None = None,
        butceli: bool = False,
        onaysiz: bool = False,
    ) -> Any:
        """`butceli=True`: istekte `budget_ms` var ve istemci `budget_ms + ağ payı` bekliyor; okuma
        zaman aşımı AP'nin sözleşmeyi çiğnediği (takıldığı) anlamına gelir → devre sayar (Ö1).

        KVKK son savunma hattı (duman E-1): projede AP veri işleme onayı (`installs.ap.consent`)
        yoksa istek **hiç gönderilmez** (`ApYarisi consent_missing`, devre saymaz). Çağıranlar zaten
        `ap_kurulu`/`guard_acik` ile süzer; bu denetim yeni bir çağrı yolunun onaysız veri
        göndermesini engeller. Tek istisna içerik silme (`onaysiz=True`): silme yükümlülüğü onay
        geri alınınca da sürer ve kişisel veri taşımaz."""
        if not ap.onay and not onaysiz:
            raise ApYarisi("AP veri işleme onayı yok; istek gönderilmedi", kod="consent_missing")
        if not ap.ap_url:
            raise ApYapilandirmaHatasi("AP adresi yok", kod="not_configured")
        if not ap.org_id:
            raise ApYapilandirmaHatasi("org kimliği yok", kod="org_missing")
        if self.devre_acik(ap.pid):
            neden = self._yanlis_yapilandirma(ap.pid)
            if neden:  # devreyi yanlış yapılandırma açtı: erişilemezlik değil (T3-Ö4)
                raise ApYapilandirmaHatasi(f"devre açık ({neden})", durum=403, kod=neden)
            raise ApErisilemez("devre açık", kod="circuit_open")
        try:
            token = self._token(ap.audience)
        except Exception as exc:
            self._hata(ap.pid)
            raise ApErisilemez("servis kimliği alınamadı", kod="token") from exc
        sa_uyusmaz = self._sa_uyumu(ap, token)
        basliklar = {
            "Authorization": f"Bearer {token}",
            "X-Aiprobe-Project": ap.pid,
            "X-Aiprobe-Org": ap.org_id,
            "Content-Type": "application/json",
        }
        try:
            yanit = self._client.request(
                yontem,
                ap.ap_url + yol,
                headers=basliklar,
                content=None if govde is None else json.dumps(govde, ensure_ascii=False),
                params=params,
                timeout=zaman_asimi_s or ZAMAN_ASIMI_S,
            )
        except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
            # AP'ye ulaşıldı ama yanıt gelmedi. Bütçeli çağrıda AP sözleşmesi (`200 + degraded`)
            # çiğnenmiştir: devre sayar. Bütçesizde ayrı yavaşlık sayacı (Ö1).
            self._hata(ap.pid, yavas=not butceli)
            raise ApErisilemez(type(exc).__name__, kod="timeout") from exc
        except httpx.HTTPError as exc:
            self._hata(ap.pid)
            raise ApErisilemez(type(exc).__name__, kod="network") from exc
        durum = yanit.status_code
        kod = _hata_kodu(yanit)
        if durum == 401 or (durum == 404 and yol.startswith("/v1/guard/")):
            # SRE-E4: Guard bağlanmamış / kimlik yanlış — AP'ye fiilen ulaşılamıyor: devre sayar,
            # Home bildirimi yazılır (dedupe); çağıran "denetlenmedi" bandına düşer.
            self._hata(ap.pid)
            try:
                self._yapilandirma(ap.pid, durum, kod)
            except Exception:
                log.warning("yapılandırma bildirimi yazılamadı (proje %s)", ap.pid)
        if durum == 403 and kod in YANLIS_YAPILANDIRMA_KODLARI:
            # T3-Ö4: TP SA ↔ org bağı tutmuyor (kalıcı). Devre sayar (her istek AP'ye gitmez) ve
            # Home bildirimi yazılır (dedupe saatte bir); SA uyuşmazlığı kendi koduyla taşınır.
            kod = "sa_mismatch" if sa_uyusmaz else kod
            self._hata(ap.pid, neden=kod)
            try:
                self._yapilandirma(ap.pid, durum, kod)
            except Exception:
                log.warning("yapılandırma bildirimi yazılamadı (proje %s)", ap.pid)
        if durum == 401 or (durum == 403 and kod in YANLIS_YAPILANDIRMA_KODLARI):
            raise ApYapilandirmaHatasi(f"AP {durum} {kod}", durum=durum, kod=kod)
        if durum == 403 and kod in YARIS_KODLARI:
            raise ApYarisi(f"AP 403 {kod}", durum=403, kod=kod)
        if durum == 429:
            raise ApErisilemez("AP 429", durum=durum, kod=kod)  # meşgul: devre saymaz
        if durum == 409 and yol == "/v1/guard/check":
            # ap-guard-v1: politika yayını sürüyor, kısa süre sonra yeniden denenir (K1). Kalıcı
            # istek hatası ya da yapılandırma düşüşü değildir; devre saymaz.
            raise ApErisilemez(f"AP 409 {kod}", durum=durum, kod=kod or "policy_publishing")
        if durum >= 500:
            self._hata(ap.pid)
            raise ApErisilemez(f"AP {durum}", durum=durum, kod=kod)
        if durum in KALICI_DURUMLAR or (durum == 403 and kod == "cross_project"):
            raise ApKaliciIstekHatasi(f"AP {durum} {kod}", durum=durum, kod=kod)
        if durum == 404:
            raise ApUcYok(f"AP 404 {kod}", durum=durum, kod=kod)
        if durum >= 400:
            raise ApYapilandirmaHatasi(f"AP {durum} {kod}", durum=durum, kod=kod)
        self._basari(ap.pid)
        if yanit.status_code == 204 or not yanit.content:
            return None
        try:
            return yanit.json()
        except ValueError as exc:
            raise ApSozlesmeHatasi("AP yanıtı JSON değil") from exc

    # ------------------------------------------------------------ ap-guard-v1

    def check(
        self, ap: ApKurulum, istek: wire.GuardCheckRequest, *, zaman_asimi_s: float | None = None
    ) -> wire.GuardCheckResponse:
        sozlesme_s = zaman_asimi(istek.budget_ms)
        za = zaman_asimi_s or sozlesme_s
        ham = self._istek(
            ap,
            "POST",
            "/v1/guard/check",
            govde=_tel(istek),
            zaman_asimi_s=za,
            # Çağıran sözleşme süresinden KISA bekliyorsa zaman aşımı AP'nin kusuru değildir.
            butceli=bool(istek.budget_ms) and za >= sozlesme_s - 1e-6,
        )
        _duyuru_kaydet(ap.pid, istek.system, ham)
        try:
            return wire.GuardCheckResponse.model_validate(ham)
        except Exception as exc:
            raise ApSozlesmeHatasi("GuardCheckResponse şemaya uymuyor") from exc

    def events(self, ap: ApKurulum, olaylar: Sequence[wire.GuardEvent]) -> wire.BatchAck:
        batch = wire.GuardEventsBatch(events=list(olaylar))
        yabanci = batch.assert_single_project(ap.pid)
        if yabanci:
            raise ValueError(f"toplu istek tek projeye ait olmalı ({len(yabanci)} yabancı olay)")
        ham = self._istek(ap, "POST", "/v1/guard/events", govde=_tel(batch))
        return wire.BatchAck.model_validate(ham)

    def feed(self, ap: ApKurulum, since: str | None) -> wire.FeedResponse:
        params = {"project": ap.pid}
        if since:
            params["since"] = since
        ham = self._istek(ap, "GET", "/v1/guard/feed", params=params)
        if not isinstance(ham, Mapping) or not isinstance(ham.get("events"), list):
            raise ApSozlesmeHatasi("FeedResponse şemaya uymuyor")
        # Zehirli olay feed'i kilitlemesin: şemaya uymayan olay atlanır (imleç yine ilerler).
        olaylar = []
        for ham_olay in ham["events"]:
            try:
                olaylar.append(wire.FeedEvent.model_validate(ham_olay))
            except Exception:
                log.warning("feed olayı sözleşmeye uymuyor; atlandı (proje %s)", ap.pid)
        try:
            return wire.FeedResponse(
                events=olaylar,
                next_cursor=ham.get("next_cursor"),
                has_more=bool(ham.get("has_more")),
            )
        except Exception as exc:
            raise ApSozlesmeHatasi("FeedResponse şemaya uymuyor") from exc

    def feedback(self, ap: ApKurulum, istek: wire.GuardFeedback) -> wire.FeedbackAck:
        ham = self._istek(ap, "POST", "/v1/guard/feedback", govde=_tel(istek))
        return wire.FeedbackAck.model_validate(ham)

    # ------------------------------------------------------------ ap-eval-v1
    # Taban adres: `installs.ap.eval_endpoint` kökü (`ApKurulum.eval_url`); yoksa Guard kökü.
    # Yol, yöntem, gövde ve yanıt modelleri vendored `contracts/ap-eval-v1.openapi.yaml` ile
    # birebir (tüketici testi: `test_ap_eval_tuketici.py`). Yanıt şemaya uymazsa
    # `ApSozlesmeHatasi`; yol parametresi desene uymazsa istek hiç gönderilmez (`ValueError`).

    def interactions(
        self, ap: ApKurulum, kayitlar: Sequence[ev.InteractionRecord]
    ) -> wire.BatchAck:
        batch = ev.InteractionIngestBatch(interactions=list(kayitlar))
        if any(k.project_id != ap.pid for k in batch.interactions):
            raise ValueError("etkileşim toplu isteği tek projeye ait olmalı")
        ham = self._istek(_eval(ap), "POST", "/v1/interactions:ingest", govde=_tel(batch))
        return _dogrula(wire.BatchAck, ham)

    def interactions_delete_content(
        self, ap: ApKurulum, istek: ev.InteractionContentDeleteRequest
    ) -> ev.InteractionContentDeleteAck:
        """`POST /v1/interactions:delete-content` (ap-eval-v1 1.1; idempotent). İçerik silinir,
        skor ve meta AP'de kalır."""
        if istek.project_id != ap.pid:
            raise ValueError("silme isteği bağlamdaki projeye ait olmalı")
        ham = self._istek(
            _eval(ap), "POST", "/v1/interactions:delete-content", govde=_tel(istek), onaysiz=True
        )
        return _dogrula(ev.InteractionContentDeleteAck, ham)

    def score(self, ap: ApKurulum, interaction_id: str) -> dict[str, Any]:
        _yol_parametresi(interaction_id, _ITEM_ID, "interaction_id")
        return self._istek(_eval(ap), "GET", f"/v1/interactions/{interaction_id}/score") or {}

    def agent_test_create(
        self, ap: ApKurulum, istek: ev.AgentTestCreateRequest
    ) -> ev.AgentTestTicket:
        """`POST /v1/agent-tests` → 202 yeni bilet / 200 aynı anahtarla mevcut bilet (idempotent:
        proje + ai_system_id + requirement_ref.key + content_hash)."""
        ham = self._istek(_eval(ap), "POST", "/v1/agent-tests", govde=_tel(istek))
        return _dogrula(ev.AgentTestTicket, ham)

    def agent_test_get(self, ap: ApKurulum, ticket_id: str) -> ev.AgentTestTicket:
        _yol_parametresi(ticket_id, _BILET, "ticket_id")
        ham = self._istek(_eval(ap), "GET", f"/v1/agent-tests/{ticket_id}")
        return _dogrula(ev.AgentTestTicket, ham)

    def case_audit(
        self,
        ap: ApKurulum,
        istek: ev.CaseAuditRequest,
        *,
        zaman_asimi_s: float = CASE_AUDIT_ZAMAN_ASIMI_S,
    ) -> ev.CaseAuditResult:
        ham = self._istek(
            _eval(ap),
            "POST",
            "/v1/eval/case-audit",
            govde=_tel(istek),
            zaman_asimi_s=zaman_asimi_s,
        )
        return _dogrula(ev.CaseAuditResult, ham)


# ------------------------------------------------------------ AP'nin kanal bütçesi duyurusu
# AP şeridi asistan kanalında ya T2'yi asenkron yapar (yanıt T0 kararıdır; `pending` > 0, T2 sonucu
# feed'den `finding.created` ile gelir) ya da kanal bütçesini büyütür (≈2,5 sn). İkincisinde AP
# yanıtına etkin bütçeyi (`budget_ms`; sözleşme dışı ek alan, `WireModel` onu yok sayar) yazarsa TP
# sonraki isteklerde bu bütçeyi ister ve istemci zaman aşımını ondan türetir (`zaman_asimi`).
# Duyuru yoksa TP kendi varsayılanında kalır. Süreç içi, proje × sistem; süre sınırı yok (her
# yanıtta yenilenir).

_DUYURU_KILIT = threading.Lock()
_DUYURULAN_BUTCE: dict[tuple[str, str], int] = {}
_BEKLEYEN_T2: dict[tuple[str, str], int] = {}


def _duyuru_kaydet(pid: str, system: str, ham: Any) -> None:
    if not isinstance(ham, Mapping):
        return
    butce = ham.get("budget_ms")
    bekleyen = ham.get("pending")
    with _DUYURU_KILIT:
        if isinstance(butce, int) and not isinstance(butce, bool) and 50 <= butce <= 60000:
            _DUYURULAN_BUTCE[(pid, system)] = butce
        if isinstance(bekleyen, int) and not isinstance(bekleyen, bool) and bekleyen >= 0:
            _BEKLEYEN_T2[(pid, system)] = bekleyen
    if isinstance(bekleyen, int) and bekleyen > 0:
        log.info(
            "AP %s kanalında T2 asenkron (%d hedef); kesin sonuç feed'den gelecek (proje %s)",
            system,
            bekleyen,
            pid,
        )


def duyurulan_butce(pid: str, system: str) -> int | None:
    """AP'nin son yanıtta bildirdiği kanal bütçesi (ms); bildirmediyse None."""
    with _DUYURU_KILIT:
        return _DUYURULAN_BUTCE.get((pid, system))


def duyurulari_temizle() -> None:
    with _DUYURU_KILIT:
        _DUYURULAN_BUTCE.clear()
        _BEKLEYEN_T2.clear()


_ITEM_ID: Final = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_BILET: Final = re.compile(r"^APT-[0-9A-HJKMNP-TV-Z]{26}$")


def _eval(ap: ApKurulum) -> ApKurulum:
    """ap-eval-v1 uçları için taban: `eval_url` (Home `installs.ap.eval_endpoint`) varsa o."""
    if ap.eval_url and ap.eval_url != ap.ap_url:
        return replace(ap, ap_url=ap.eval_url)
    return ap


def _yol_parametresi(deger: str, desen: re.Pattern[str], ad: str) -> None:
    if not isinstance(deger, str) or not desen.fullmatch(deger):
        raise ValueError(f"{ad} sözleşme desenine uymuyor")


def _dogrula(model: Any, ham: Any) -> Any:
    try:
        return model.model_validate(ham)
    except Exception as exc:
        raise ApSozlesmeHatasi(f"{model.__name__} şemaya uymuyor") from exc


def _tel(model: Any) -> dict[str, Any]:
    from tp_core.vendor.ap_contracts import to_wire

    return to_wire(model)


def _token_email(token: str) -> str | None:
    """ID token yükündeki `email` (imza doğrulanmaz: yalnız kendi token'ımızın tanısı)."""
    import base64

    try:
        govde = token.split(".")[1]
        veri = json.loads(base64.urlsafe_b64decode(govde + "=" * (-len(govde) % 4)))
    except Exception:
        return None
    e = veri.get("email") if isinstance(veri, Mapping) else None
    return e.strip().lower() if isinstance(e, str) and e.strip() else None


def _hata_kodu(yanit: httpx.Response) -> str | None:
    if yanit.status_code < 400:
        return None
    try:
        v = yanit.json()
    except ValueError:
        return None
    kod = v.get("error") if isinstance(v, Mapping) else None
    return kod if isinstance(kod, str) else None


_TEKIL: HttpAgentProbe | None = None
_TEKIL_KILIT = threading.Lock()


def istemci() -> HttpAgentProbe:
    """Süreç başına tekil istemci."""
    global _TEKIL
    with _TEKIL_KILIT:
        if _TEKIL is None:
            _TEKIL = HttpAgentProbe()
        return _TEKIL


def istemci_ayarla(i: HttpAgentProbe | None) -> None:
    """Testler: sahte transport'lu istemci (None → sıfırla)."""
    global _TEKIL
    with _TEKIL_KILIT:
        _TEKIL = i


def ap_gorunumu(pid: str) -> ApKurulum:
    return kurulum(pid)
