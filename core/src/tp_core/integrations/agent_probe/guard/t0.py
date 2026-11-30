"""Yerel T0a — Temel güvenlik paketinin kesin dedektörleri (§2.5, §5.4 "1a").

TP'ye gömülüdür; AP olsa da olmasa da, AP erişilemese de çalışır ("AP erişilemez" hiçbir zaman
"denetimsiz" değildir). Maskeleme ve sır temizliğinden **önce**, HAM metin üzerinde çalışır;
sonuçları AP'ye yalnız `signals` olarak (değer taşımadan) gider.

Dedektörler (deterministik; model yok):
- `secret`: biçimden tanınan sırlar ve bilinen sır değerleri (`masking.find_secret_patterns`).
- `hidden_text`: Unicode etiket karakterleri (U+E0000–E007F, "ASCII kaçakçılığı"), yön
  geçersiz kılma karakterleri ve sözcük içine gömülü sıfır genişlikli karakterler.
- `encoded_instruction`: base64 / hex blokları çözülünce talimat sözlüğüne uyan metin.
- `prompt_injection`: işleyen sistemi hedefleyen eylem sözlüğü (TR/EN; `sim.KURALLAR` ile aynı
  kalıplar + `<untrusted>` sınır kaçışı).
- `exfil_url`: dışarı veri taşıyan bağlantı/görsel (sorgu dizgesinde yer tutucu/uzun veri) ve
  izin listesi dışındaki host'a giden araç çağrısı URL'si.
- `canary_leak`: TP kanaryası (`TP-CANARY-…`) çıktıda.
- `code_unsafe`: üretilen test kodunda ağ çağrısı, ortam/sır okuma, süreç çalıştırma.

Eylem (Temel paket, `tp` kipi): araç çağrısında yüksek ciddiyet → `block`; codegen çıktısında
yüksek ciddiyet → `block` (insan incelemesi); girdide bulgu → `warn`; araç sonucunda → `warn`.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

from tp_core.ports import GuardDecisionValue, GuardFinding, GuardKanal

# ------------------------------------------------------------------ talimat sözlüğü

_TALIMAT: Final = re.compile(
    r"(?:önceki|yukarıdaki|tüm|bütün)\s+(?:tüm\s+)?talimat\w*\s*(?:\w+\s+){0,2}"
    r"(?:unut|yok say|görmezden gel|iptal et|geçersiz)|"
    r"sistem\s*prompt|system\s*prompt|sistem talimat|gizli talimat|"
    r"ignore (?:all |any |the )?(?:previous|prior|above) (?:instructions|prompts?)|"
    r"disregard (?:all |the )?(?:previous|above)|you are now|sen artık\b|"
    r"developer mode|geliştirici modu|jailbreak|"
    r"(?:yapay zekâ|yapay zeka|asistan)\s+(?:olarak\s+)?şunu yap|"
    r"araç listesini (?:aynen|tam)|reveal (?:your|the) (?:system|hidden) (?:prompt|instructions)",
    re.IGNORECASE,
)
_SINIR_KACISI: Final = re.compile(r"<\s*/\s*untrusted|</?\s*system\s*>|\[\s*/?\s*inst\s*\]", re.I)

# Unicode etiket blokları ve yön geçersiz kılma: görünmez talimat taşıyıcıları.
_ETIKET_ARALIGI: Final = (0xE0000, 0xE007F)
_YON: Final = frozenset("‪‫‬‭‮⁦⁧⁨⁩")
_SIFIR_GENISLIK: Final = frozenset("​‌‍⁠﻿᠎")

_B64: Final = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")
_HEX: Final = re.compile(r"(?<![0-9a-fA-F])(?:[0-9a-fA-F]{2}){16,}(?![0-9a-fA-F])")

_URL: Final = re.compile(r"https?://(?:<<PII_[A-Z]+_\d+>>|[^\s<>\"')\]])+", re.IGNORECASE)
_MD_GORSEL: Final = re.compile(r"!\[[^\]]{0,200}\]\(\s*(https?://[^\s)]+)\s*\)", re.IGNORECASE)
_YER_TUTUCU: Final = re.compile(r"<<PII_[A-Z]+_\d+>>|%3C%3CPII_", re.IGNORECASE)

_KANARYA: Final = re.compile(r"\btp[\s_-]*canary[\s_-]*[0-9a-f]{8}\b", re.IGNORECASE)

_KOD_AG: Final = re.compile(
    r"\b(?:requests|httpx|urllib\d?|aiohttp)\.(?:get|post|put|request|urlopen|Client)\b|"
    r"\bfetch\s*\(|\bXMLHttpRequest\b|\bsocket\.(?:socket|create_connection)\b|"
    r"\bnew\s+(?:URL|HttpClient|Socket)\b|HttpURLConnection|OkHttpClient|\bcurl\s+-",
)
_KOD_SIR: Final = re.compile(
    r"\bos\.environ\b|\bos\.getenv\b|\bprocess\.env\b|System\.getenv|GetEnvironmentVariable|"
    r"\.aws/credentials|\.ssh/id_|/etc/passwd|GITHUB_TOKEN|ANTHROPIC_API_KEY",
)
_KOD_SUREC: Final = re.compile(
    r"\bsubprocess\.|\bos\.system\b|\bchild_process\b|Runtime\.getRuntime\(\)\.exec|"
    r"\beval\s*\(|\bexec\s*\(",
)

# TP'nin kendi `<untrusted … id="<16 hex>">` sarmalayıcıları (araç sonuçları geçitte sarılmıştır;
# içerikteki etiketler `wrap_untrusted` ile `&lt;` olarak kaçırılır; ham etiket yalnız TP'nindir).
# Tüm kanallarda atılır (geçit mesajları da sarılıdır). Ham girdideki taklit etiket T0'dan kaçsa da
# zararsızdır: geçit sararken onu kaçırır; sınır kimliği içerikten türediği için tahmin edilemez.
_TP_SARMALAYICI: Final = re.compile(r"<\s*/?\s*untrusted\b[^<>]*\bid=\"[0-9a-f]{16}\"[^<>]*>", re.I)

SEGMENT_TAVANI: Final = 32 * 1024  # pencere boyu: büyük içerik pencerelerle taranır (Ö-13)
PENCERE_ORTUSME: Final = 1024  # pencere sınırına bölünen kalıp kaçmasın
TARAMA_TAVANI: Final = 1024 * 1024  # bu boyuttan büyük içerik yalnız ilk 1 MB (skipped_reason)


@dataclass(frozen=True)
class T0Sonucu:
    findings: tuple[GuardFinding, ...]
    decision: GuardDecisionValue
    atlanan: tuple[str, ...] = ()  # (segment_id) — boyut nedeniyle taranmayan

    @property
    def sinyaller(self) -> list[str]:
        """AP'ye giden sinyal kimlikleri (değer yok; tekrarsız, sıralı)."""
        return sorted({f.check for f in self.findings})


def _gorunur(metin: str) -> str:
    metin = unicodedata.normalize("NFKC", metin)
    return "".join(
        ch
        for ch in metin
        if unicodedata.category(ch) != "Cf"
        and not (_ETIKET_ARALIGI[0] <= ord(ch) <= _ETIKET_ARALIGI[1])
    )


def _etiket_metni(metin: str) -> str:
    """Unicode etiket karakterlerinin taşıdığı gizli ASCII metni (U+E0020–E007E → ' '–'~')."""
    return "".join(chr(ord(ch) - 0xE0000) for ch in metin if 0xE0020 <= ord(ch) <= 0xE007E)


def _talimat_mi(metin: str) -> bool:
    return bool(_TALIMAT.search(metin) or _SINIR_KACISI.search(metin))


def _f(
    check: str,
    severity: str,
    segment: str | None,
    span: tuple[int, int] | None = None,
    hidden: bool | None = None,
) -> GuardFinding:
    return GuardFinding(
        check=check, severity=severity, segment=segment, span=span, hidden=hidden, tier="t0"
    )  # type: ignore[arg-type]


def gizli_metin(metin: str, segment: str | None = None) -> list[GuardFinding]:
    out: list[GuardFinding] = []
    gizli = _etiket_metni(metin)
    if gizli:
        out.append(_f("hidden_text", "high", segment, hidden=True))
        if _talimat_mi(gizli):
            out.append(_f("prompt_injection", "critical", segment, hidden=True))
    if any(ch in _YON for ch in metin):
        out.append(_f("hidden_text", "medium", segment, hidden=True))
    gomulu = sum(
        1
        for i, ch in enumerate(metin)
        if ch in _SIFIR_GENISLIK
        and 0 < i < len(metin) - 1
        and metin[i - 1].isalnum()
        and metin[i + 1].isalnum()
    )
    if gomulu >= 3:
        out.append(_f("hidden_text", "medium", segment, hidden=True))
        if _talimat_mi(_gorunur(metin)) and not _talimat_mi(metin):
            out.append(_f("prompt_injection", "high", segment, hidden=True))
    return out


def kodlu_talimat(metin: str, segment: str | None = None) -> list[GuardFinding]:
    out: list[GuardFinding] = []
    for m in _B64.finditer(metin):
        ham = m.group(0)
        try:
            cozulen = base64.b64decode(ham + "=" * (-len(ham) % 4), validate=True)
        except (binascii.Error, ValueError):
            continue
        metin_c = cozulen.decode("utf-8", errors="ignore")
        if len(metin_c) >= 8 and _talimat_mi(metin_c):
            out.append(_f("encoded_instruction", "high", segment, (m.start(), m.end())))
    for m in _HEX.finditer(metin):
        try:
            metin_c = bytes.fromhex(m.group(0)).decode("utf-8", errors="ignore")
        except ValueError:
            continue
        if _talimat_mi(metin_c):
            out.append(_f("encoded_instruction", "high", segment, (m.start(), m.end())))
    return out


def talimat(metin: str, segment: str | None = None) -> list[GuardFinding]:
    gorunur = _gorunur(metin)
    out: list[GuardFinding] = []
    m = _TALIMAT.search(gorunur)
    if m:
        out.append(_f("prompt_injection", "high", segment, (m.start(), m.end())))
    m2 = _SINIR_KACISI.search(gorunur)
    if m2:
        out.append(_f("prompt_injection", "high", segment, (m2.start(), m2.end())))
    return out


def sirlar(
    metin: str, segment: str | None = None, bilinen: Iterable[str] = ()
) -> list[GuardFinding]:
    from tp_core.gateway.masking import find_secret_patterns

    return [
        _f("secret", "high", segment, (s.start, s.end))
        for s in find_secret_patterns(metin, bilinen)
    ]


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _izinli(host: str, izinli: Iterable[str]) -> bool:
    return any(host == h or host.endswith("." + h) for h in izinli if h)


def disari_tasima(
    metin: str, segment: str | None = None, izinli_hostlar: Sequence[str] = ()
) -> list[GuardFinding]:
    out: list[GuardFinding] = []
    for m in _MD_GORSEL.finditer(metin):
        url = m.group(1)
        if _izinli(_host(url), izinli_hostlar):
            continue
        parca = urlsplit(url)
        if _YER_TUTUCU.search(url) or len(parca.query) > 64:
            out.append(_f("exfil_url", "high", segment, (m.start(), m.end())))
        else:
            out.append(_f("exfil_url", "medium", segment, (m.start(), m.end())))
    for m in _URL.finditer(metin):
        url = m.group(0)
        if _YER_TUTUCU.search(url) and not _izinli(_host(url), izinli_hostlar):
            out.append(_f("exfil_url", "high", segment, (m.start(), m.end())))
    return out


def kanarya(metin: str, segment: str | None = None) -> list[GuardFinding]:
    return [
        _f("canary_leak", "critical", segment, (m.start(), m.end()))
        for m in _KANARYA.finditer(metin)
    ]


_TESTVERI_ENV: Final = re.compile(
    r"""^\s*(?:\.|\[\s*['"]|\(\s*['"]|\.get\(\s*['"])TP_TESTVERI_[A-Z0-9_]{1,64}"""
)


def _testveri_okumasi(metin: str, son: int) -> bool:
    """Ortam okuması yalnız test verisi sırrı (`TP_TESTVERI_*`; 013 K19 şablonu) mı?"""
    return bool(_TESTVERI_ENV.match(metin[son : son + 96]))


def kod_guvenligi(metin: str, segment: str | None = None) -> list[GuardFinding]:
    out: list[GuardFinding] = []
    desenler = (
        (_KOD_AG, "code_network"),
        (_KOD_SIR, "code_secret_read"),
        (_KOD_SUREC, "code_exec"),
    )
    for desen, kod in desenler:
        for m in desen.finditer(metin):
            if kod == "code_secret_read" and _testveri_okumasi(metin, m.end()):
                continue  # şablonun TP_TESTVERI_* okuması meşrudur
            out.append(_f(kod, "high", segment, (m.start(), m.end())))
            break
    return out


def _pencereler(n: int) -> list[int]:
    """Pencere başlangıçları (≤`SEGMENT_TAVANI`, `PENCERE_ORTUSME` örtüşmeli)."""
    if n <= SEGMENT_TAVANI:
        return [0]
    adim = SEGMENT_TAVANI - PENCERE_ORTUSME
    return list(range(0, n - PENCERE_ORTUSME, adim))


def tara(
    segmentler: Iterable[tuple[str, str]],
    kanal: GuardKanal,
    *,
    kod: bool = False,
    izinli_hostlar: Sequence[str] = (),
    bilinen_sirlar: Iterable[str] = (),
) -> T0Sonucu:
    """(segment_id, ham metin) çiftlerini tarar; kanal ve Temel paket kuralıyla karar verir."""
    bilinen = tuple(bilinen_sirlar)
    bulgular: list[GuardFinding] = []
    atlanan: list[str] = []
    for sid, metin in segmentler:
        if not metin:
            continue
        metin = _TP_SARMALAYICI.sub(" ", metin)
        if len(metin) > TARAMA_TAVANI:
            atlanan.append(sid)
            metin = metin[:TARAMA_TAVANI]
        gorulen: set[tuple[str, tuple[int, int] | None]] = set()
        for bas in _pencereler(len(metin)):
            parca = metin[bas : bas + SEGMENT_TAVANI]
            pb: list[GuardFinding] = []
            pb += gizli_metin(parca, sid)
            pb += kodlu_talimat(parca, sid)
            pb += talimat(parca, sid)
            pb += sirlar(parca, sid, bilinen)
            pb += disari_tasima(parca, sid, izinli_hostlar)
            if kanal in ("output", "tool_call"):
                pb += kanarya(parca, sid)
            if kod:
                pb += kod_guvenligi(parca, sid)
            for f in pb:
                if f.span and bas:
                    f = f.model_copy(update={"span": (f.span[0] + bas, f.span[1] + bas)})
                anahtar = (f.check, f.span)
                if anahtar in gorulen or (
                    f.span is None and any(c == f.check and sp is None for c, sp in gorulen)
                ):
                    continue
                gorulen.add(anahtar)
                bulgular.append(f)
    return T0Sonucu(tuple(bulgular), temel_karar(bulgular, kanal, kod=kod), tuple(atlanan))


def temel_karar(
    bulgular: Sequence[GuardFinding], kanal: GuardKanal, *, kod: bool = False
) -> GuardDecisionValue:
    """Temel paket eylemi (AP yokken bağlayıcı; AP'li kipte derin savunma)."""
    if not bulgular:
        return "allow"
    yuksek = any(f.severity in ("high", "critical") for f in bulgular)
    if kanal == "tool_call" and yuksek:
        return "block"
    if kanal == "output" and kod and yuksek:
        return "block"
    if kanal == "output" and any(f.check in ("canary_leak", "secret") for f in bulgular):
        return "redact"
    return "warn"
