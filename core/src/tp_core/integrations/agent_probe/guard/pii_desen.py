"""AP'nin proje için onayladığı ek PII desenleri (§5.4-2; `pii_patterns@policy_version`).

AP Kurulum Zekâsı onaylanan desenleri Guard feed'inde `policy.published` olayıyla yayınlar. Tür
vendored `ap_contracts`'ta YOKTUR (paket elle değiştirilmez): `wire.FeedEvent` veriyi ham `dict`
taşır, burada yerel modelle (`PiiDesenYayini`) doğrulanır. Her yayın projenin TAM desen kümesini
taşır; boş liste "ek desen yok" demektir.

Güvenlik: desen metni dışarıdan (AP) gelir ve TP sürecinde her AP yükünde koşar. Bu yüzden AP'deki
kurallarla aynı RE2 uyumlu alt küme ve ReDoS koruması uygulanır (`desen_reddi`); desen hem feed'den
yazılırken hem de maskeleyiciye yüklenirken yeniden doğrulanır. Yerleşik türlerle (IBAN, TCKN,
EMAIL, PHONE) çakışan tür reddedilir: ek desen yerleşik tanıyıcının yer tutucusunu gölgelemez.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import Annotated, Any, Final

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from tp_core.gateway.masking import RECOGNIZERS

OLAY_TURU: Final = "policy.published"
DESEN_TAVANI: Final = 16
DESEN_UZUNLUGU: Final = 256
GENISLIK_TAVANI: Final = 64

_TUR_RE: Final = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
SURUM_RE: Final = re.compile(r"^p-[0-9]{1,9}$")
YERLESIK_TURLER: Final[frozenset[str]] = frozenset(
    {"IBAN", "TCKN", "EMAIL", "PHONE", *(r.kind for r in RECOGNIZERS)}
)

# RE2 dışı ya da geri izlemeyi patlatabilen yapılar (AP doğrulayıcısıyla aynı liste).
_YASAK: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("geri_basvuru", re.compile(r"\\[1-9]")),
    ("bakis", re.compile(r"\(\?(?:=|!|<=|<!)")),
    ("adli_geri_basvuru", re.compile(r"\(\?P=")),
    ("kosullu", re.compile(r"\(\?\(")),
    ("atomik", re.compile(r"\(\?>")),
    ("unicode_sinifi", re.compile(r"\\[pP]\{")),
    ("sahiplenici", re.compile(r"(?:[*+?]|\})\+")),
    ("ic_ice_niceleyici", re.compile(r"\([^()]*[+*][^()]*\)[+*{]")),
)


def _genislik(desen: str) -> tuple[int, int]:
    try:
        from re import _parser as ayristirici  # type: ignore[attr-defined]
    except ImportError:  # pragma: no cover — Python < 3.11
        import sre_parse as ayristirici  # type: ignore[no-redef]
    en_dar, en_genis = ayristirici.parse(desen).getwidth()
    return int(en_dar), int(en_genis)


def desen_reddi(desen: str) -> str | None:
    """Ret nedeni (kısa kod) ya da kabul için None. Desen metni nedene YAZILMAZ."""
    if not isinstance(desen, str) or not desen:
        return "bos"
    if len(desen) > DESEN_UZUNLUGU:
        return "uzun"
    for neden, yasak in _YASAK:
        if yasak.search(desen):
            return neden
    try:
        derli = re.compile(desen)
    except (re.error, RecursionError, OverflowError):
        return "derlenemez"
    try:
        en_dar, en_genis = _genislik(desen)
    except Exception:
        return "derlenemez"
    if en_genis > GENISLIK_TAVANI:
        return "genis"
    if en_dar == 0:  # sıfır genişlikli eşleşme (ör. `\b`): her yerde boş yer tutucu üretir
        return "fazla_genel"
    if derli.search("") is not None or derli.fullmatch("a") is not None:
        return "fazla_genel"
    return None


def tur_reddi(tur: str) -> str | None:
    if not isinstance(tur, str) or not _TUR_RE.match(tur):
        return "tur_bicimi"
    if tur in YERLESIK_TURLER:
        return "yerlesik_tur"
    return None


def oge_reddi(tur: str, desen: str) -> str | None:
    return tur_reddi(tur) or desen_reddi(desen)


def desen_ozeti(ogeler: Iterable[Mapping[str, Any]]) -> str:
    """`sha256:` + kanonik JSON (`[{kind, pattern}]` sırayla, anahtarlar sıralı, boşluksuz)."""
    kanonik = json.dumps(
        [{"kind": o["kind"], "pattern": o["pattern"]} for o in ogeler],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return "sha256:" + hashlib.sha256(kanonik.encode("utf-8")).hexdigest()


class PiiDesenOgesi(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    kind: Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,31}$")]
    pattern: Annotated[str, StringConstraints(max_length=DESEN_UZUNLUGU)]
    proposal_id: Annotated[str, StringConstraints(max_length=128)] | None = None


class PiiDesenYayini(BaseModel):
    """`policy.published` olayının `data`'sı (AP sözleşmesi; yerel kopya)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    pid: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    policy_version: Annotated[str, StringConstraints(pattern=r"^p-[0-9]{1,9}$")]
    pii_patterns: list[PiiDesenOgesi] = Field(max_length=DESEN_TAVANI)
    pii_patterns_digest: Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
    published_at: datetime

    def ozet_gecerli(self) -> bool:
        return desen_ozeti(o.model_dump() for o in self.pii_patterns) == self.pii_patterns_digest


def suz(ogeler: Sequence[PiiDesenOgesi]) -> tuple[list[dict[str, str]], int]:
    """(doğrulamayı geçen `{kind, pattern}` listesi, reddedilen sayısı)."""
    kabul: list[dict[str, str]] = []
    reddedilen = 0
    for o in ogeler:
        if oge_reddi(o.kind, o.pattern) is not None:
            reddedilen += 1
            continue
        kabul.append({"kind": o.kind, "pattern": o.pattern})
    return kabul, reddedilen
