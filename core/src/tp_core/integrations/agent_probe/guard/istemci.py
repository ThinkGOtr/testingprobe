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
- Devre kesici (proje başına): art arda 3 erişim hatası → 60 sn çağrı yapılmaz (`ApErisilemez`).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

import httpx

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, kurulum
from tp_core.vendor.ap_contracts import evaluation as ev
from tp_core.vendor.ap_contracts import guard as wire

log = logging.getLogger(__name__)

ZAMAN_ASIMI_S: Final = 5.0
DEVRE_ESIGI: Final = 3
DEVRE_SURESI_S: Final = 60.0
YARIS_KODLARI: Final = frozenset({"consent_missing", "not_installed"})


class ApHatasi(Exception):
    def __init__(self, mesaj: str, *, durum: int | None = None, kod: str | None = None) -> None:
        super().__init__(mesaj)
        self.durum = durum
        self.kod = kod


class ApYapilandirmaHatasi(ApHatasi):
    """401 / 403 cross_org / eksik org ya da adres."""


class ApYarisi(ApHatasi):
    """403 consent_missing | not_installed (kurulum/onay yarışı)."""


class ApErisilemez(ApHatasi):
    """Zaman aşımı, bağlantı hatası, 5xx, 429, devre açık."""


class ApSozlesmeHatasi(ApHatasi):
    """Yanıt sözleşmeye uymuyor (şema). Erişilemezlik gibi ele alınır."""


@dataclass
class _Devre:
    hata: int = 0
    acik_until: float = 0.0


TokenSaglayici = Callable[[str], str]


def _varsayilan_bildirim(pid: str) -> None:
    from tp_core.integrations.agent_probe.guard import bildirim

    bildirim.devre_acildi(pid)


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
    ) -> None:
        self._token = token or _varsayilan_token
        # Devre açılınca (proje başına) çağrılır: Home bildirim merkezi (`bildirim.devre_acildi`).
        self._devre_acildi = devre_acildi if devre_acildi is not None else _varsayilan_bildirim
        self._client = httpx.Client(
            transport=transport, timeout=zaman_asimi_s, follow_redirects=False
        )
        self._saat = saat
        self._kilit = threading.Lock()
        self._devreler: dict[str, _Devre] = {}

    # ------------------------------------------------------------ devre kesici

    def devre_acik(self, pid: str) -> bool:
        with self._kilit:
            d = self._devreler.get(pid)
            return bool(d and d.acik_until > self._saat())

    def _basari(self, pid: str) -> None:
        with self._kilit:
            self._devreler.pop(pid, None)

    def _hata(self, pid: str) -> bool:
        """Hata sayar; devre bu hatayla açıldıysa True (çağıran bildirim yazabilir)."""
        with self._kilit:
            d = self._devreler.setdefault(pid, _Devre())
            d.hata += 1
            if d.hata >= DEVRE_ESIGI and d.acik_until <= self._saat():
                d.acik_until = self._saat() + DEVRE_SURESI_S
                d.hata = 0
                acildi = True
            else:
                acildi = False
        if acildi:
            try:
                self._devre_acildi(pid)
            except Exception:  # bildirim hatası çağrıyı etkilemez
                log.warning("devre bildirimi yazılamadı (proje %s)", pid)
        return acildi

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
    ) -> Any:
        if not ap.ap_url:
            raise ApYapilandirmaHatasi("AP adresi yok", kod="not_configured")
        if not ap.org_id:
            raise ApYapilandirmaHatasi("org kimliği yok", kod="org_missing")
        if self.devre_acik(ap.pid):
            raise ApErisilemez("devre açık", kod="circuit_open")
        try:
            token = self._token(ap.audience)
        except Exception as exc:
            self._hata(ap.pid)
            raise ApErisilemez("servis kimliği alınamadı", kod="token") from exc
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
        except httpx.HTTPError as exc:
            self._hata(ap.pid)
            raise ApErisilemez(type(exc).__name__, kod="network") from exc
        kod = _hata_kodu(yanit)
        if yanit.status_code == 401 or (yanit.status_code == 403 and kod == "cross_org"):
            raise ApYapilandirmaHatasi(
                f"AP {yanit.status_code} {kod}", durum=yanit.status_code, kod=kod
            )
        if yanit.status_code == 403 and kod in YARIS_KODLARI:
            raise ApYarisi(f"AP 403 {kod}", durum=403, kod=kod)
        if yanit.status_code == 429 or yanit.status_code >= 500:
            self._hata(ap.pid)
            raise ApErisilemez(f"AP {yanit.status_code}", durum=yanit.status_code, kod=kod)
        if yanit.status_code >= 400:
            raise ApYapilandirmaHatasi(
                f"AP {yanit.status_code} {kod}", durum=yanit.status_code, kod=kod
            )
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
        ham = self._istek(
            ap, "POST", "/v1/guard/check", govde=_tel(istek), zaman_asimi_s=zaman_asimi_s
        )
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

    def interactions(
        self, ap: ApKurulum, kayitlar: Sequence[ev.InteractionRecord]
    ) -> wire.BatchAck:
        batch = ev.InteractionIngestBatch(interactions=list(kayitlar))
        if any(k.project_id != ap.pid for k in batch.interactions):
            raise ValueError("etkileşim toplu isteği tek projeye ait olmalı")
        ham = self._istek(ap, "POST", "/v1/interactions:ingest", govde=_tel(batch))
        return wire.BatchAck.model_validate(ham)

    def interactions_delete_content(
        self, ap: ApKurulum, istek: ev.InteractionContentDeleteRequest
    ) -> ev.InteractionContentDeleteAck:
        """`POST /v1/interactions:delete-content` (ap-eval-v1 1.1; idempotent). İçerik silinir,
        skor ve meta AP'de kalır."""
        if istek.project_id != ap.pid:
            raise ValueError("silme isteği bağlamdaki projeye ait olmalı")
        ham = self._istek(ap, "POST", "/v1/interactions:delete-content", govde=_tel(istek))
        try:
            return ev.InteractionContentDeleteAck.model_validate(ham)
        except Exception as exc:
            raise ApSozlesmeHatasi("InteractionContentDeleteAck şemaya uymuyor") from exc

    def score(self, ap: ApKurulum, interaction_id: str) -> dict[str, Any]:
        return self._istek(ap, "GET", f"/v1/interactions/{interaction_id}/score") or {}

    def agent_test_create(
        self, ap: ApKurulum, istek: ev.AgentTestCreateRequest
    ) -> ev.AgentTestTicket:
        ham = self._istek(ap, "POST", "/v1/agent-tests", govde=_tel(istek))
        return ev.AgentTestTicket.model_validate(ham)

    def agent_test_get(self, ap: ApKurulum, ticket_id: str) -> ev.AgentTestTicket:
        ham = self._istek(ap, "GET", f"/v1/agent-tests/{ticket_id}")
        return ev.AgentTestTicket.model_validate(ham)

    def case_audit(
        self, ap: ApKurulum, istek: ev.CaseAuditRequest, *, zaman_asimi_s: float = 120.0
    ) -> ev.CaseAuditResult:
        ham = self._istek(
            ap, "POST", "/v1/eval/case-audit", govde=_tel(istek), zaman_asimi_s=zaman_asimi_s
        )
        return ev.CaseAuditResult.model_validate(ham)


def _tel(model: Any) -> dict[str, Any]:
    from tp_core.vendor.ap_contracts import to_wire

    return to_wire(model)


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
