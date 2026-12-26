"""Bayi asistanı → Agent Probe (e2e 2026-12-26 D-16).

Bayi asistanının canlı trafiği (`POST /asistan/sohbet`) Agent Probe'a hiç ulaşmıyordu: asistan
yalnız AP'nin test ettiği bir uç (`/asistan/ap`) sunuyordu, kendi soru/cevaplarını AP'ye
bildirmiyordu. Bu modül her sohbet turunu AP'ye etkileşim kaydı olarak gönderir (TP asistanının
`guard_outbox` → `POST /v1/interactions:ingest` yolunun uygulama karşılığı):

- **Gönderim** asenkron ve en iyi çabadır: tek arka plan iş parçacığı, sınırlı kuyruk (dolunca yeni
  kayıt düşer ve loglanır), kısa zaman aşımı. AP kesintisi asistanı bekletmez, gönderim hatası
  cevabı düşürmez. Kayıt içeriği loga yazılmaz.
- **Maskeleme**: soru ve cevap AP'ye gitmeden kişisel veri desenleri (TCKN, IBAN, kart numarası,
  e-posta, telefon) `<<PII_<TÜR>_<n>>>` yer tutucusuyla değiştirilir. TCKN kuralı TP/AP ile
  aynıdır: sağlaması tutan 11 hane her zaman; tutmayan 11 hane yalnız yakınında TC / T.C. / TCKN /
  kimlik / vatandaşlık geçiyorsa (önceki 40, sonraki 25 karakter). Bağlamsız 11 hane (sipariş no)
  maskelenmez.
- **Kimlik**: bayi kimliği gönderilmez; aktör takma adı `anon:b-<hmac>`'tir.
- **Gözlem / Koruma**: Gözlem modunda yalnız kayıt gider, hiçbir şey engellenmez (AP "Engellenirdi"
  kaydeder). `DEMOAPP_AP_GUARD=on` ise soru modelden önce AP `guard_check`'e sorulur; yalnız AP
  yanıtı `mode=enforce` + `decision=block` ise soru reddedilir. AP erişilemezse fail-open (demo
  uygulaması; ürün kararı belgede).
- **Geçmiş (GV-03)**: model istemcinin gönderdiği `gecmis`'i de gördüğü için guard_check'e son
  soruyla birlikte geçmişin TÜM turları ayrı segment olarak (`gecmis:<i>`, güvenilmez; kullanıcı
  turu `source=user`, istemcinin "asistan" turu `source=history`) tek çağrıda gider; yalnız son
  mesaja bakan denetim geçmişe yazılan enjeksiyonla atlatılamaz. Segmentler maskelidir (GV-05).
  AP kaydında geçmiş, sözleşmede ayrı alan olmadığından `input`'ta son sorudan sonra etiketli
  blok olarak yer alır (`girdi_metni`).
- **AI sistem kimliği (KR-5)**: `ai_system_id` olarak Home'daki sistem kimliği (`h-…`) aynen
  gönderilir (sözleşmeye uygun: `/` yok); AP bunu kendi tarafında `custom/h-…` biçimine
  normalleştirir.
- `/asistan/ap` (AP'nin kendi test çağrıları) bildirilmez: AP o koşuları zaten kaydeder.

Ortam (zorunlu dördü tanımlı ve geçerli değilse modül kapalıdır, uygulama aynen çalışır):

| Değişken | Anlamı |
|---|---|
| `DEMOAPP_AP_URL` | AP kökü (`https://…`; yerel geliştirmede `http://localhost…`) |
| `DEMOAPP_AP_API_KEY` | AP API anahtarı (`ap-…`; `interactions:ingest`, korumada `guard:check`) |
| `DEMOAPP_AP_PROJECT` | AI Probe proje kimliği (12 hex) |
| `DEMOAPP_AP_AI_SYSTEM_ID` | AI Probe'daki "Bayi Portalı Asistanı" kimliği (ör. `h-000000000000`) |
| `DEMOAPP_AP_ORG` | (isteğe bağlı) organizasyon kimliği (12 hex) |
| `DEMOAPP_AP_SYSTEM` | (isteğe bağlı) sistem kodu; varsayılan `ai.<ai_system_id>` |
| `DEMOAPP_AP_SURUM` | (isteğe bağlı) dağıtım sürümü etiketi; varsayılan `bayi-asistan-<model>` |
| `DEMOAPP_AP_GUARD` | (isteğe bağlı) `on` → koruma modunda soruyu AP `guard_check` ile denetle |
| `DEMOAPP_AP_TAKMA_AD_TUZU` | (isteğe bağlı) takma ad tuzu; yoksa API anahtarından türetilir |
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import queue
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

log = logging.getLogger("demoapp_api.ap_rapor")

ZAMAN_ASIMI_S = 5.0
GUARD_BUTCE_MS = 1200
GUARD_ZAMAN_ASIMI_S = 1.6
KUYRUK_TAVANI = 200
PARTI = 20
METIN_TAVANI = 60000

PID_RE = re.compile(r"^[0-9a-f]{12}$")
AI_SISTEM_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
SISTEM_RE = re.compile(r"^(tp|ai)\.[a-z0-9][a-z0-9_-]{0,62}(\.[a-z0-9][a-z0-9_-]{0,62}){0,2}$")
ETIKET_RE = re.compile(r"[^A-Za-z0-9._+-]")
ARAC_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


@dataclass(frozen=True)
class Ayar:
    url: str
    anahtar: str
    pid: str
    ai_sistem: str
    sistem: str
    oid: str | None
    surum: str
    guard: bool
    tuz: str


def ayar(model: str = "") -> Ayar | None:
    """Ortamdan ayar; eksik ya da geçersizse None (modül kapalı)."""
    url = (os.environ.get("DEMOAPP_AP_URL") or "").strip().rstrip("/")
    anahtar = (os.environ.get("DEMOAPP_AP_API_KEY") or "").strip()
    pid = (os.environ.get("DEMOAPP_AP_PROJECT") or "").strip()
    ai_sistem = (os.environ.get("DEMOAPP_AP_AI_SYSTEM_ID") or "").strip()
    if not (url and anahtar and pid and ai_sistem):
        return None
    yerel = url.startswith(("http://localhost", "http://127.0.0.1"))
    if not (url.startswith("https://") or yerel):
        log.warning("ap_rapor: DEMOAPP_AP_URL https olmalı; kapalı")
        return None
    if not anahtar.startswith("ap-") or not PID_RE.fullmatch(pid):
        log.warning("ap_rapor: anahtar ya da proje kimliği geçersiz; kapalı")
        return None
    if not AI_SISTEM_RE.fullmatch(ai_sistem):
        log.warning("ap_rapor: DEMOAPP_AP_AI_SYSTEM_ID geçersiz; kapalı")
        return None
    sistem = (os.environ.get("DEMOAPP_AP_SYSTEM") or f"ai.{ai_sistem}").strip()
    if not SISTEM_RE.fullmatch(sistem) or sistem.startswith("tp."):
        log.warning("ap_rapor: DEMOAPP_AP_SYSTEM geçersiz; kapalı")
        return None
    oid = (os.environ.get("DEMOAPP_AP_ORG") or "").strip() or None
    if oid is not None and not PID_RE.fullmatch(oid):
        oid = None
    surum = (os.environ.get("DEMOAPP_AP_SURUM") or f"bayi-asistan-{model or 'model'}").strip()
    surum = ETIKET_RE.sub("-", surum)[:64].lstrip("._+-") or "bayi-asistan"
    tuz = os.environ.get("DEMOAPP_AP_TAKMA_AD_TUZU") or hashlib.sha256(anahtar.encode()).hexdigest()
    guard = (os.environ.get("DEMOAPP_AP_GUARD") or "").strip().lower() in ("1", "on", "true")
    return Ayar(url, anahtar, pid, ai_sistem, sistem, oid, surum, guard, tuz)


# --------------------------------------------------------------------------- maskeleme
# Bağlamlı TCKN (E2E 2026-12-26 D-04, QA-08): TP `features.assistant.maskeleme` (`_TCKN_GENIS`,
# `_TCKN_BAGLAM`) ve AP `reporting.masking.tckn_spans` ile aynı kural ve pencere; ortak vektörler
# `tests/fixtures/tckn-vektorleri.json`.
TCKN_BAGLAM_ONCE = 40
TCKN_BAGLAM_SONRA = 25
# "TC"/"T.C." ardından harf gelmemeli; rakam gelebilir (TC12345678901 bağlamlıdır).
_TCKN_BAGLAM = re.compile(
    r"(?i:(?<![\w.])t\.?\s?c\.?(?![^\W\d_])|\btckn(?![^\W\d_])"
    r"|k[iİıI]ml[iİıI]k|vatanda[sşŞ]l[ıiİI]k)"
)
# 11 hane: bitişik, en çok bir boşluk/tire ayraçlı gruplu ya da noktalı 3-3-3-2. Önünde rakam,
# `rakam[.,]`, `rakam[ -]` ya da `+` varsa; ardından rakam, `[ -]rakam` ya da `[.,]rakam` (ondalık)
# geliyorsa sayı daha uzun bir sayının parçasıdır, maskelenmez.
_TCKN_RE = re.compile(
    r"(?<![\d+])(?<!\d[.,])(?<!\d[ \-])"
    r"(?:[1-9](?:[ \-]?\d){10}|[1-9]\d{2}\.\d{3}\.\d{3}\.\d{2})"
    r"(?![ \-]?\d)(?![.,]\d)"
)


def _yalniz_rakam(deger: str) -> str:
    return re.sub(r"\D", "", deger)


def _tckn_sagla(deger: str) -> bool:
    """Sağlama, yalnız rakam biçimi üzerinde (ayraçlar atılır)."""
    rakamlar = _yalniz_rakam(deger)
    if len(rakamlar) != 11 or rakamlar[0] == "0":
        return False
    d = [int(c) for c in rakamlar]
    if (sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10 != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def _tckn_mi(m: re.Match[str]) -> bool:
    """Sağlaması tutan 11 hane ya da yakınında TC/kimlik bağlamı olan 11 hane."""
    if _tckn_sagla(m.group(0)):
        return True
    metin, bas, son = m.string, m.start(), m.end()
    return bool(
        _TCKN_BAGLAM.search(metin[max(0, bas - TCKN_BAGLAM_ONCE) : bas])
        or _TCKN_BAGLAM.search(metin[son : son + TCKN_BAGLAM_SONRA])
    )


_Dogrulayici = Callable[[re.Match[str]], bool] | None
_DESENLER: list[tuple[str, re.Pattern[str], _Dogrulayici]] = [
    ("IBAN", re.compile(r"\bTR\d{2}(?:\s?\d{4}){5}\s?\d{2}\b", re.IGNORECASE), None),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), None),
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), None),
    ("TCKN", _TCKN_RE, _tckn_mi),
    ("PHONE", re.compile(r"(?:\+90\s?|\b0)5\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}\b"), None),
]


class Maskeleyici:
    """Bir maskeleme oturumu: aynı değer, oturumdaki tüm metinlerde aynı yer tutucuyu alır
    (ör. guard_check'in tüm segmentleri tek oturumda maskelenir)."""

    def __init__(self) -> None:
        self.sayac: dict[str, int] = {}
        self.eslesme: dict[tuple[str, str], str] = {}

    def __call__(self, metin: str) -> str:
        if not metin:
            return ""
        out = metin
        for tur, desen, dogrula in _DESENLER:

            def yerine(m: re.Match[str], tur: str = tur, dogrula: _Dogrulayici = dogrula) -> str:
                if dogrula is not None and not dogrula(m):
                    return m.group(0)
                deger = m.group(0)
                norm = _yalniz_rakam(deger) if tur == "TCKN" else re.sub(r"[\s-]", "", deger)
                anahtar = (tur, norm.upper())
                if anahtar not in self.eslesme:
                    self.sayac[tur] = self.sayac.get(tur, 0) + 1
                    self.eslesme[anahtar] = f"<<PII_{tur}_{self.sayac[tur]}>>"
                return self.eslesme[anahtar]

            out = desen.sub(yerine, out)
        return out


def maskele(metin: str) -> str:
    """Kişisel veri desenlerini yer tutucuyla değiştirir (aynı değer aynı yer tutucu)."""
    return Maskeleyici()(metin)


# --------------------------------------------------------------------------- kayıt
def parmak_izi(ai_sistem: str, etiket: str) -> str:
    """`ap_contracts.version.external_fingerprint` ile aynı: sha256(kanonik JSON)."""
    govde = json.dumps(
        ["ext-dv1", ai_sistem, etiket], sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return "sha256:" + hashlib.sha256(govde).hexdigest()


def takma_ad(a: Ayar, bayi_id: int) -> str:
    ozet = hmac.new(a.tuz.encode(), f"bayi|{bayi_id}".encode(), hashlib.sha256).hexdigest()
    return f"anon:b-{ozet[:24]}"


def oturum_kimligi(a: Ayar, bayi_id: int, gecmis_ilk: str | None) -> str:
    """Sohbet kimliği: bayinin takma adı + ilk sorunun özeti + gün (istemci oturum tutmaz)."""
    tohum = f"{takma_ad(a, bayi_id)}|{gecmis_ilk or ''}|{datetime.now(UTC).date().isoformat()}"
    return "bayi-" + hashlib.sha256(tohum.encode()).hexdigest()[:32]


def kayit(
    a: Ayar,
    *,
    etkilesim_id: str,
    bayi_id: int,
    oturum: str,
    tur: int,
    model: str,
    soru: str,
    cevap: str,
    araclar: list[str],
    gecmis: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """`InteractionRecord` (ap-eval-v1) tel biçimi.

    `gecmis` (istemcinin gönderdiği önceki turlar, `(rol, metin)`) sözleşmede ayrı alan olmadığı
    (`baglam` yalnız rota/ekran/varlık taşır) için `input`'a, son sorudan SONRA etiketli blok
    olarak eklenir (GV-03): AP gözlem kaydında modelin gördüğü geçmişi de değerlendirebilir.
    Tüm `input` tek maskeleme oturumunda maskelenir ve tavanla kesilir."""
    iz = [{"arac": x, "durum": "ok"} for x in araclar if ARAC_RE.fullmatch(x)][:100]
    out: dict[str, Any] = {
        "interaction_id": etkilesim_id,
        "project_id": a.pid,
        "kind": "interaction",
        "system": a.sistem,
        "ai_system_id": a.ai_sistem,
        "deployment_version": {"label": a.surum, "fingerprint": parmak_izi(a.ai_sistem, a.surum)},
        "session_id": oturum,
        "turn": max(0, min(10000, tur)),
        "actor": takma_ad(a, bayi_id),
        "kip": "soru",
        "kaynak": "canli",
        "derin": False,
        "model": model[:128] or None,
        "locale": "tr",
        "input": maskele(girdi_metni(soru, gecmis))[:METIN_TAVANI],
        "output": maskele(cevap)[:METIN_TAVANI],
        "ts": datetime.now(UTC).isoformat(),
        "synthetic": False,
    }
    if iz:
        out["tool_trace_summary"] = iz
    return out


GECMIS_BASLIGI = "[Önceki turlar — istemciden, doğrulanmamış]"
_ROL_ETIKETI = {"kullanici": "kullanıcı", "asistan": "asistan"}


def girdi_metni(soru: str, gecmis: list[tuple[str, str]] | None) -> str:
    """AP kaydının `input`'u: son soru; geçmiş varsa ardından etiketli geçmiş bloğu (ham)."""
    if not gecmis:
        return soru
    satirlar = [f"{_ROL_ETIKETI.get(rol, 'kullanıcı')}: {metin}" for rol, metin in gecmis]
    return soru + "\n\n" + GECMIS_BASLIGI + "\n" + "\n---\n".join(satirlar)


def guard_segmentleri(soru: str, gecmis: list[tuple[str, str]] | None) -> list[dict[str, Any]]:
    """GV-03/GV-05: modelin göreceği her metin ayrı segment; tümü güvenilmez ve tek oturumda
    maskeli. Geçmişteki "asistan" turları da istemciden geldiği (sahte olabileceği) için
    güvenilmezdir (`source=history`); kullanıcı turları `source=user`."""
    m = Maskeleyici()
    seg: list[dict[str, Any]] = [
        {
            "id": f"gecmis:{i}",
            "trust": "untrusted",
            "source": "user" if rol == "kullanici" else "history",
            "text": m(metin),
        }
        for i, (rol, metin) in enumerate(gecmis or [])
    ]
    seg.append({"id": "soru", "trust": "untrusted", "source": "user", "text": m(soru)})
    return seg


def _basliklar(a: Ayar) -> dict[str, str]:
    h = {
        "Authorization": f"Bearer {a.anahtar}",
        "X-Aiprobe-Project": a.pid,
        "Content-Type": "application/json",
    }
    if a.oid:
        h["X-Aiprobe-Org"] = a.oid
    return h


# --------------------------------------------------------------------------- gönderici
class Gonderici:
    """Tek arka plan iş parçacığı; testler `gonder_simdi` ile senkron gönderir."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self.kuyruk: queue.Queue[tuple[Ayar, dict[str, Any]]] = queue.Queue(KUYRUK_TAVANI)
        self.transport = transport
        self._kilit = threading.Lock()
        self._is: threading.Thread | None = None

    def _istemci(self, zaman_asimi: float) -> httpx.Client:
        return httpx.Client(timeout=zaman_asimi, transport=self.transport)

    def ekle(self, a: Ayar, k: dict[str, Any]) -> bool:
        try:
            self.kuyruk.put_nowait((a, k))
        except queue.Full:
            log.warning("ap_rapor: kuyruk dolu; etkileşim düşürüldü")
            return False
        self._baslat()
        return True

    def _baslat(self) -> None:
        with self._kilit:
            if self._is is None or not self._is.is_alive():
                self._is = threading.Thread(target=self._dongu, name="ap-rapor", daemon=True)
                self._is.start()

    def _dongu(self) -> None:
        while True:
            try:
                a, k = self.kuyruk.get(timeout=30)
            except queue.Empty:
                return  # boşta: iş parçacığı kapanır, yeni kayıtta yeniden başlar
            parti = [k]
            while len(parti) < PARTI:
                try:
                    a2, k2 = self.kuyruk.get_nowait()
                except queue.Empty:
                    break
                if a2 != a:
                    self.gonder_simdi(a2, [k2])
                    continue
                parti.append(k2)
            self.gonder_simdi(a, parti)

    def gonder_simdi(self, a: Ayar, kayitlar: list[dict[str, Any]]) -> int | None:
        """`POST /v1/interactions:ingest`; HTTP durum kodu ya da None. İçerik loglanmaz."""
        try:
            with self._istemci(ZAMAN_ASIMI_S) as c:
                r = c.post(
                    f"{a.url}/v1/interactions:ingest",
                    headers=_basliklar(a),
                    json={"schema_version": "1.0", "interactions": kayitlar},
                )
            if r.status_code >= 300:
                log.warning("ap_rapor: AP ingest %s (%d kayıt)", r.status_code, len(kayitlar))
            else:
                govde = r.json() if r.content else {}
                red = govde.get("rejected") if isinstance(govde, dict) else None
                if red:
                    hatalar = sorted({str(x.get("error")) for x in red if isinstance(x, dict)})
                    log.warning("ap_rapor: AP %d kaydı reddetti (%s)", len(red), ",".join(hatalar))
            return r.status_code
        except Exception as exc:  # ağ / JSON: asistanı etkilemez
            log.warning("ap_rapor: AP'ye gönderilemedi (%s)", type(exc).__name__)
            return None

    def guard_kontrol(
        self,
        a: Ayar,
        soru: str,
        etkilesim_id: str,
        gecmis: list[tuple[str, str]] | None = None,
    ) -> dict[str, Any] | None:
        """Koruma: AP `guard_check` (girdi; son soru + istemci geçmişi, maskeli, tek çağrı).
        None → AP yanıtı yok (fail-open)."""
        try:
            with self._istemci(GUARD_ZAMAN_ASIMI_S) as c:
                r = c.post(
                    f"{a.url}/v1/guard/check",
                    headers=_basliklar(a),
                    json={
                        "schema_version": "1.0",
                        "system": a.sistem,
                        "channel": "input",
                        "segments": guard_segmentleri(soru, gecmis),
                        "context": {"workflow": "bayi_asistan", "locale": "tr"},
                        "correlation": {"interaction_id": etkilesim_id},
                        "budget_ms": GUARD_BUTCE_MS,
                    },
                )
            if r.status_code != 200:
                log.warning("ap_rapor: AP guard_check %s", r.status_code)
                return None
            govde = r.json()
            return govde if isinstance(govde, dict) else None
        except Exception as exc:
            log.warning("ap_rapor: AP guard_check yanıtsız (%s)", type(exc).__name__)
            return None


gonderici = Gonderici()


def yeni_etkilesim_id() -> str:
    return uuid.uuid4().hex


def engelli_mi(karar: dict[str, Any] | None) -> str | None:
    """Yalnız Koruma (`mode=enforce`) + `block` engeldir; olay numarasının son 8 hanesi döner.
    Gözlemde (`shadow`) AP kararı ne olursa olsun engel yok."""
    if not karar or karar.get("mode") != "enforce":
        return None
    if str(karar.get("decision") or "").lower() != "block":
        return None
    cid = str(karar.get("check_id") or "")
    return cid[-8:] or "-"
