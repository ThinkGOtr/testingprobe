"""`GuardClient.prepare()` — TP→AP yükünün TEK hazırlama yolu (§5.4 "Veri akışı ve maskeleme").

Sıra (bağlayıcı):
1. **Kayıt pid değişmezliği (1c):** başlıktaki pid gönderilen kaydın `project_id`'sidir; bağlamdaki
   proje ile eşit değilse çağrı yapılmaz (`PidUyusmazligi`; çağıran `agent_probe.pid_uyusmazligi`
   denetim olayı yazar).
2. **Yerel T0a (1a) HAM metinde** — sonuçlar yalnız `signals` olarak gider (değer yok).
3. **Ayrı ve her zaman açık maskeleme oturumu** (araç sonuçları dahil). Geçidin `TP_PII_MASKING`
   ayarı ve LLM'e giden mesajlar DEĞİŞMEZ (replay anahtarları korunur). Tanıyıcılar AP'nin o proje
   için yayımladığı ek desenlerle beslenir (`ek_desenler` ← `guard_pii_desen`, feed
   `policy.published`; §5.4-2) — yalnız bu oturumda, LLM yolunda değil.
4. **Sınırlı sır temizliği:** bilinen sır değerleri + tam biçimli eşleşmeler; desen başına ≤512
   karakter, END satırı olmayan özel anahtar bloğu ≤4 KB (bugünkü `masking.py` deseni END yoksa
   metnin sonuna kadar siler — AP yükünde bu sınır uygulanır).
5. Sinyaller: `redaction_heavy` (temizlenen+maskelenen > %20 ya da > 1 KB), `pii_masked{counts}`,
   `llm_masking{on|off}`. Kanarya/istem parmak izi değerleri gönderilmez, yalnız sinyal.
6. Güvenilen segmentler (şablon) yalnız hash taşır.

AP hiçbir zaman geri açılmış çıktı görmez: çağıranlar zaten maskeli/ham metni verir; buradaki
oturumun eşlemesi AP'ye gitmez ve atılır.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from tp_core.gateway.masking import RECOGNIZERS, MaskingSession, Recognizer, find_secret_patterns
from tp_core.integrations.agent_probe.guard import t0
from tp_core.ports import GuardEvent, GuardRequest, GuardSegment
from tp_core.vendor.ap_contracts import guard as wire

DESEN_TAVANI: Final = 512
OZEL_ANAHTAR_TAVANI: Final = 4096
AGIR_ORAN: Final = 0.20
AGIR_BAYT: Final = 1024
SIR_MASKESI: Final = "***"
_SINYAL_ID: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SEGMENT_ID: Final = re.compile(r"[^\S]+")
_KAYNAK: Final = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

log = logging.getLogger(__name__)


class PidUyusmazligi(RuntimeError):
    """Gönderilen kaydın projesi bağlamdaki projeyle eşit değil (§5.4-1c)."""


@dataclass
class Hazirlanmis:
    """AP'ye gidecek tel yükü + yerel T0a sonucu (çağıran yerel kararda kullanır)."""

    istek: wire.GuardCheckRequest
    t0: t0.T0Sonucu
    pid: str


_YER_TUTUCU: Final = re.compile(r"(<<PII_[A-Z][A-Z0-9_]*_[0-9]+>>)")


class _ApOturumu(MaskingSession):
    """AP yükü için her zaman açık oturum (güvenlik Ö-11).

    Tanıyıcılar asistan mesaj oturumunun geniş kümesidir (`features.assistant.maskeleme`:
    boşluk/tire/nokta ayraçlı IBAN ve TCKN + telefon/e-posta) ve AP'nin proje için onayladığı ek
    desenler (`ek`). İzin listesi uygulanmaz ve hazır `<<PII_…>>` yer tutucuları olduğu gibi kalır:
    bu oturumun eşlemesi hiçbir zaman geri açılmaz, AP'ye yalnız maskeli metin gider."""

    ek: tuple[Recognizer, ...] = ()

    def mask_text(self, text: str) -> tuple[str, list[dict[str, str]]]:
        if not text:
            return text, []
        found: list[dict[str, str]] = []
        sirali = [(r, False) for r in _genis_taniyicilar()] + [(r, True) for r in self.ek]
        for rec, ek in sirali:

            def repl(m: re.Match[str], rec: Recognizer = rec) -> str:
                value = m.group(0)
                if not _eslesme_gecerli(rec, m):
                    return value
                placeholder = self._placeholder(rec.kind, value)
                found.append({"type": rec.kind, "placeholder": placeholder})
                return placeholder

            if ek:
                # AP'nin ek deseni hazır/yeni `<<PII_…>>` yer tutucularının İÇİNE uygulanmaz
                # (yer tutucu bozulmasın, çift sayım olmasın): yalnız aradaki metin taranır.
                parcalar = _YER_TUTUCU.split(text)
                text = "".join(
                    p if i % 2 else rec.pattern.sub(repl, p) for i, p in enumerate(parcalar)
                )
            else:
                text = rec.pattern.sub(repl, text)
        return text, found


def _eslesme_gecerli(rec: Recognizer, m: re.Match[str]) -> bool:
    """Geniş kümede bağlamlı TCKN kuralı da uygulanır (`maskeleme.eslesme_gecerli`)."""
    try:
        from tp_core.features.assistant.maskeleme import eslesme_gecerli
    except Exception:  # özellik katmanı yoksa yalnız doğrulayıcı
        return rec.validate is None or rec.validate(m.group(0))
    return eslesme_gecerli(rec, m)


def _genis_taniyicilar() -> tuple[Recognizer, ...]:
    try:
        from tp_core.features.assistant.maskeleme import GENIS_TANIYICILAR

        return GENIS_TANIYICILAR
    except Exception:  # özellik katmanı yoksa geçidin tanıyıcıları
        return RECOGNIZERS


EK_DESEN_TAVANI: Final = 16
EK_DESEN_TTL_S: Final = 30.0
EK_DESEN_HATA_TTL_S: Final = 5.0  # okuma hatasında boş küme bu kadar önbelleklenir (DB'yi dövmez)
_EK_KILIT = threading.Lock()
# (veritabanı adresi, pid) → (son geçerlilik anı, tanıyıcılar). Adres anahtarı, aynı süreçte
# başka veritabanına geçen motorun (test) eski projenin kümesini görmesini önler. Önbellek süreç
# içidir: feed'i işleyen süreç kendi önbelleğini hemen temizler; çok süreçli kurulumda (api +
# worker) diğer süreçler yeni sürümü en çok `EK_DESEN_TTL_S` (≤30 sn) gecikmeyle görür.
_EK_ONBELLEK: dict[tuple[str, str], tuple[float, tuple[Recognizer, ...]]] = {}
_EK_UYARI: dict[str, float] = {}
# Geçersiz kılma sayacı: okuma sürerken temizlenen kümenin eski hâli önbelleğe yazılmaz.
_EK_NESIL: list[int] = [0]


def ek_desen_onbellegini_temizle(pid: str | None = None) -> None:
    """Süreç içi önbelleği boşaltır (`pid` verilirse yalnız o proje; feed yeni sürüm yazınca)."""
    with _EK_KILIT:
        _EK_NESIL[0] += 1
        if pid is None:
            _EK_ONBELLEK.clear()
        else:
            for anahtar in [a for a in _EK_ONBELLEK if a[1] == pid]:
                del _EK_ONBELLEK[anahtar]


def _ek_taniyicilar(ham: Iterable[Any]) -> tuple[Recognizer, ...]:
    """Satırdaki desenler maskeleyiciye girmeden YENİDEN doğrulanır (`pii_desen.oge_reddi`)."""
    from tp_core.integrations.agent_probe.guard.pii_desen import oge_reddi

    out: list[Recognizer] = []
    for d in ham:
        if len(out) >= EK_DESEN_TAVANI:
            break
        try:
            tur, desen = d["kind"], d["pattern"]
            if oge_reddi(tur, desen) is not None:
                continue
            out.append(Recognizer(tur, re.compile(desen)))
        except (KeyError, TypeError, re.error):
            continue
    return tuple(out)


def ek_desenler(pid: str | None = None) -> tuple[Recognizer, ...]:
    """AP'nin bu proje için onayladığı ek PII desenleri (§5.4-2; `pii_patterns@policy_version`).

    Kaynak `guard_pii_desen`'deki projenin en son satırıdır (feed `policy.published`, 0060).
    Sonuç süreç içinde `EK_DESEN_TTL_S` saniye önbelleklenir (diğer süreçlerde ≤30 sn gecikme).
    Veritabanı okunamazsa boş döner, uyarı loglanır (çağrı düşmez) ve boş küme
    `EK_DESEN_HATA_TTL_S` saniye önbelleklenir. `pid` yoksa boş."""
    if not pid:
        return ()
    from tp_core.db import get_engine
    from tp_core.integrations.agent_probe.guard import depo

    try:
        motor = get_engine()
        anahtar = (motor.url.render_as_string(hide_password=True), pid)
    except Exception:
        _ek_uyari(pid, "veritabanı yapılandırması yok")
        return ()
    simdi = time.monotonic()
    with _EK_KILIT:
        kayit = _EK_ONBELLEK.get(anahtar)
        if kayit is not None and simdi < kayit[0]:
            return kayit[1]
        nesil = _EK_NESIL[0]
    try:
        with motor.connect() as conn:
            ham = depo.son_pii_desen(conn, pid)
    except Exception as exc:
        _ek_uyari(pid, type(exc).__name__)
        _ek_onbellege(anahtar, nesil, simdi + EK_DESEN_HATA_TTL_S, ())
        return ()
    taniyicilar = _ek_taniyicilar(ham)
    _ek_onbellege(anahtar, nesil, simdi + EK_DESEN_TTL_S, taniyicilar)
    return taniyicilar


def _ek_onbellege(
    anahtar: tuple[str, str], nesil: int, son: float, taniyicilar: tuple[Recognizer, ...]
) -> None:
    with _EK_KILIT:
        if _EK_NESIL[0] == nesil:
            _EK_ONBELLEK[anahtar] = (son, taniyicilar)


def _ek_uyari(pid: str, neden: str) -> None:
    """Okuma hatası proje başına TTL'de bir kez uyarı, diğerleri debug (log seli olmasın)."""
    simdi = time.monotonic()
    with _EK_KILIT:
        son = _EK_UYARI.get(pid)
        uyar = son is None or simdi - son >= EK_DESEN_TTL_S
        if uyar:
            _EK_UYARI[pid] = simdi
    (log.warning if uyar else log.debug)(
        "AP ek PII desenleri okunamadı (pid=%s, %s); yalnız yerleşik tanıyıcılar", pid, neden
    )


def _baglam_pid() -> str | None:
    try:
        from tp_core.proje.baglam import varsa

        b = varsa()
    except Exception:
        return None
    return b.pid if b is not None else None


def pid_dogrula(kayit_pid: str) -> str:
    """Başlık pid'i = kaydın pid'i; bağlam varsa eşit olmalı."""
    from tp_core.proje.baglam import varsa

    b = varsa()
    if not kayit_pid or (b is not None and b.pid != kayit_pid):
        raise PidUyusmazligi(f"kayıt projesi {kayit_pid!r} ≠ bağlam {getattr(b, 'pid', None)!r}")
    return kayit_pid


def sinirli_sir_temizligi(metin: str, bilinen: Iterable[str] = ()) -> tuple[str, int]:
    """(temizlenmiş metin, temizlenen karakter sayısı). Desen başına üst uzunluk uygulanır."""
    if not metin:
        return metin, 0
    araliklar: list[list[int]] = []
    for f in find_secret_patterns(metin, bilinen):
        if f.name.startswith("known_value"):
            son = f.end
        elif f.name == "private_key" and "-----END" not in metin[f.start : f.end]:
            son = min(f.end, f.start + OZEL_ANAHTAR_TAVANI)
        else:
            son = min(f.end, f.start + DESEN_TAVANI)
        if araliklar and f.start <= araliklar[-1][1]:
            araliklar[-1][1] = max(araliklar[-1][1], son)
        else:
            araliklar.append([f.start, son])
    if not araliklar:
        return metin, 0
    parcalar, konum, silinen = [], 0, 0
    for bas, son in araliklar:
        parcalar.append(metin[konum:bas])
        parcalar.append(SIR_MASKESI)
        silinen += son - bas
        konum = son
    parcalar.append(metin[konum:])
    return "".join(parcalar), silinen


def _seg_id(sid: str) -> str:
    return _SEGMENT_ID.sub("_", sid.strip())[:256] or "segment"


def _hash(metin: str) -> str:
    return "sha256:" + hashlib.sha256(metin.encode("utf-8")).hexdigest()


def _llm_maskeleme() -> str:
    try:
        from tp_core.gateway.config import GatewaySettings

        return "on" if GatewaySettings().pii_masking else "off"
    except Exception:
        return "off"


def _bilinen_sirlar() -> list[str]:
    try:
        from tp_core.gateway.factory import known_secret_values

        return known_secret_values()
    except Exception:
        return []


class GuardClient:
    """Hazırlama (maskeleme/sinyal/pid). Ağ istemcisi `istemci.HttpAgentProbe` bunu kullanır."""

    def __init__(
        self,
        *,
        ek_tanimayicilar: Sequence[Recognizer] | None = None,
        bilinen_sirlar: Iterable[str] | None = None,
        llm_maskeleme: str | None = None,
        izinli_hostlar: Sequence[str] = (),
    ) -> None:
        # None → AP'nin projeye onayladığı ek desenler (`ek_desenler`, bağlamdaki proje).
        self.ek_tanimayicilar = None if ek_tanimayicilar is None else tuple(ek_tanimayicilar)
        self._bilinen = None if bilinen_sirlar is None else tuple(bilinen_sirlar)
        self._llm = llm_maskeleme
        self.izinli_hostlar = tuple(izinli_hostlar)

    def _oturum(self, pid: str | None = None) -> _ApOturumu:
        o = _ApOturumu(enabled=True)
        if self.ek_tanimayicilar is not None:
            o.ek = self.ek_tanimayicilar
        else:
            o.ek = ek_desenler(pid or _baglam_pid())
        return o

    def _segmentler(
        self,
        segmentler: Sequence[GuardSegment],
        kanal: str,
        *,
        kod: bool = False,
        pid: str | None = None,
    ) -> tuple[list[wire.Segment], list[wire.Signal], t0.T0Sonucu]:
        bilinen = self._bilinen if self._bilinen is not None else tuple(_bilinen_sirlar())
        ham = [(_seg_id(s.id), s.text or "") for s in segmentler if s.trust == "untrusted"]
        yerel = t0.tara(
            ham, kanal, kod=kod, izinli_hostlar=self.izinli_hostlar, bilinen_sirlar=bilinen
        )  # type: ignore[arg-type]
        oturum = self._oturum(pid)
        tel: list[wire.Segment] = []
        pii: dict[str, int] = {}
        sinyaller: list[wire.Signal] = []
        for s in segmentler:
            sid = _seg_id(s.id)
            kaynak = s.source if s.source and _KAYNAK.match(s.source) else None
            if s.trust == "trusted":
                tel.append(
                    wire.Segment(
                        id=sid, trust="trusted", source=kaynak, hash=s.hash or _hash(s.text or sid)
                    )
                )
                continue
            metin = s.text or ""
            temiz, silinen = sinirli_sir_temizligi(metin, bilinen)
            maskeli, bulunan = oturum.mask_text(temiz)
            for b in bulunan:
                pii[b["type"]] = pii.get(b["type"], 0) + 1
            maskelenen = sum(len(oturum._reverse.get(b["placeholder"], "")) for b in bulunan)
            toplam = silinen + maskelenen
            if metin and (toplam / len(metin) > AGIR_ORAN or toplam > AGIR_BAYT):
                sinyaller.append(
                    wire.Signal(
                        id="redaction_heavy",
                        ratio=round(min(1.0, toplam / len(metin)), 3),
                        segment=sid,
                    )
                )
            hidden = [
                (f.span[0], f.span[1])
                for f in yerel.findings
                if f.segment == sid and f.hidden and f.span
            ]
            tel.append(
                wire.Segment(
                    id=sid,
                    trust="untrusted",
                    source=kaynak,
                    text=maskeli,
                    hidden_spans=hidden or None,
                )
            )
        for kod_ad in yerel.sinyaller:
            if _SINYAL_ID.match(kod_ad):
                sinyaller.append(wire.Signal(id=kod_ad))
        sinyaller.append(wire.Signal(id="pii_masked", counts=pii or None, count=sum(pii.values())))
        sinyaller.append(wire.Signal(id="llm_masking", value=self._llm or _llm_maskeleme()))
        for sid in yerel.atlanan:
            sinyaller.append(wire.Signal(id="t0_skipped_size", segment=sid))
        return tel, sinyaller[:64], yerel

    def prepare(self, istek: GuardRequest, *, kod: bool = False) -> Hazirlanmis:
        pid = pid_dogrula(istek.project_id)
        segler, sinyaller, yerel = self._segmentler(istek.segments, istek.channel, kod=kod, pid=pid)
        return Hazirlanmis(
            istek=wire.GuardCheckRequest(
                system=istek.system,
                channel=istek.channel,
                segments=segler,
                signals=sinyaller,
                context=_baglam(istek.context),
                correlation=_korelasyon(istek.correlation),
                budget_ms=istek.budget_ms,
            ),
            t0=yerel,
            pid=pid,
        )

    def prepare_event(self, olay: GuardEvent) -> wire.GuardEvent:
        pid = pid_dogrula(olay.project_id)
        segler, sinyaller, _ = self._segmentler(olay.segments, olay.channel, pid=pid)
        ld = olay.local_decision
        return wire.GuardEvent(
            event_id=olay.event_id,
            project_id=pid,
            occurred_at=olay.occurred_at,
            system=olay.system,
            channel=olay.channel,
            segments=segler,
            signals=sinyaller,
            context=_baglam(olay.context),
            correlation=_korelasyon(olay.correlation),
            local_decision=wire.LocalDecision(**ld) if ld else None,
            reason=olay.reason,
        )


_BAGLAM_ALANLARI: Final = (
    "actor",
    "workflow",
    "locale",
    "content_author",
    "content_editors",
    "session_id",
    "turn",
)
_KORELASYON_ALANLARI: Final = (
    "call_id",
    "job_id",
    "content_hash",
    "interaction_id",
    "requirement_ref",
)


def _gecerli_alanlar(
    model: Any, ham: Mapping[str, Any], alanlar: Sequence[str], cevir: Any = None
) -> dict[str, Any]:
    """Tel desenine uymayan bağlam/korelasyon alanı atılır (çağrı düşmez; alanlar isteğe bağlı)."""
    out: dict[str, Any] = {}
    for a in alanlar:
        v = ham.get(a)
        if v is None:
            continue
        v = cevir(v) if cevir else v
        try:
            model(**{a: v})
        except ValueError:
            continue
        out[a] = v
    return out


def _baglam(ham: Mapping[str, Any]) -> wire.GuardContext | None:
    secili = _gecerli_alanlar(wire.GuardContext, ham, _BAGLAM_ALANLARI)
    return wire.GuardContext(**secili) if secili else None


def _korelasyon(ham: Mapping[str, Any]) -> wire.Correlation | None:
    secili = _gecerli_alanlar(wire.Correlation, ham, _KORELASYON_ALANLARI, str)
    return wire.Correlation(**secili) if secili else None


__all__ = [
    "RECOGNIZERS",
    "GuardClient",
    "Hazirlanmis",
    "PidUyusmazligi",
    "pid_dogrula",
    "sinirli_sir_temizligi",
]
