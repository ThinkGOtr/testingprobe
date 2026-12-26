"""Asistanın maskeleyicisi ve mesaj başına tek oturumu (AI-ASISTAN-PLANI §5.0).

İşleyici mesaj başına bir kez `oturum = mesaj_oturumu(maskeleyici())` açar ve aynı oturumu geçide
(`run_agent(..., masking_session=oturum)`), `DataTools(..., session=oturum)`'a ve yeni araçların
sarmalayıcısına (`tools.base.AracBaglami.oturum`) verir. Böylece yer tutucular
(`<<PII_EMAIL_1>>`) soru, geçmiş, bağlam ve tüm araç sonuçları boyunca tekildir; son çıktının
maskesi aynı oturumla açılır.

Yapılandırma geçidinkinin aynısıdır (`gateway/factory.py`): `TP_PII_MASKING` +
`rules/pii-allowlist.yaml`.
Geçit kurulmasa da (sözlük/şablon/kapalı kip) maskeleyici kurulur.

**TCKN ve IBAN her zaman maskelenir** (specs/013-asistan-guvenlik §5.1): `TP_PII_MASKING`
kapalıyken de mesaj oturumu (`AsistanMaskeOturumu`) bu iki türü yer tutucuya çevirir; telefon ve
e-posta bayrağa bağlı kalır. Ayrıntılar sınıf belgesinde.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from tp_core.gateway.config import GatewaySettings, find_rules_dir
from tp_core.gateway.factory import load_pii_allowlist
from tp_core.gateway.masking import (
    PLACEHOLDER_RE,
    RECOGNIZERS,
    MaskingSession,
    PiiMasker,
    Recognizer,
    iban_valid,
    tckn_valid,
)

# Bayrak kapalıyken de maskelenen türler (tanıyıcı sırası `RECOGNIZERS`'daki gibi: önce IBAN).
ZORUNLU_TURLER: Final = frozenset({"IBAN", "TCKN"})


def _iban_genis_gecerli(deger: str) -> bool:
    return iban_valid(re.sub(r"[\s-]", "", deger))


def _tckn_genis_gecerli(deger: str) -> bool:
    return tckn_valid(re.sub(r"[\s.-]", "", deger))


# Asistan oturumunun IBAN/TCKN tanıyıcıları geçidinkilerin (`RECOGNIZERS`) üst kümesidir: boşluk
# ya da tire ayraçlı yazımı da alır (`TR33-0006-1005-…`, `TR33  0006  1005…` çift boşluk,
# `100 000 001 46`); TCKN ayrıca noktalı 3-3-3-2 gruplamayla (`100.000.001.46`). Noktalı yazım
# yalnız bu gruplamada tanınır: ondalık/sürüm sayıları (`1.234.567,89`, `4.111.1111.1111`)
# karışmasın; aynı gruplamadaki bir IPv4 adresi sağlamayı (~%1) tutarsa maskelenir (yalnız
# maske, kullanıcı cevapta kendi yazdığını görür). Global tanıyıcılar değişmez (iş hattının
# maskeleme davranışı aynı kalır); genişletme yalnız asistan mesajında. TCKN'de sol sınır ayraçlı
# bir sayı dizisinin ortasından başlamayı da engeller. Önündeki tek nokta yalnız `rakam.` ise
# engeller (`T.C.12345678901` tanınır; QA-08).
# Ortak vektörler: `tests/fixtures/tckn-vektorleri.json`.
_IBAN_GENIS: Final = Recognizer(
    "IBAN",
    re.compile(r"\bTR\d{2}(?:[ \-]{0,2}\d){22}(?![ \-]{0,2}\d)", re.IGNORECASE),
    _iban_genis_gecerli,
)
_TCKN_GENIS: Final = Recognizer(
    "TCKN",
    re.compile(
        r"(?<![\d+])(?<!\d[.,])(?<!\d[ \-])"
        r"(?:[1-9](?:[ \-]?\d){10}|[1-9]\d{2}\.\d{3}\.\d{3}\.\d{2})"
        r"(?![ \-]?\d)(?![.,]\d)"
    ),
    _tckn_genis_gecerli,
)
_ZORUNLU_TANIYICILAR: Final[tuple[Recognizer, ...]] = (_IBAN_GENIS, _TCKN_GENIS)

# Bağlamlı TCKN (E2E 2026-12-26 D-04; AP `reporting.masking.tckn_spans` ile aynı kural): sağlaması
# tutmayan 11 hane de, sayıdan önceki `TCKN_BAGLAM_ONCE` ya da sonraki `TCKN_BAGLAM_SONRA`
# karakterde TC / T.C. / TCKN / kimlik / vatandaşlık geçiyorsa maskelenir (kullanıcı numarayı
# yanlış yazsa da kimlik numarası niyetiyle yazdı). "TC"/"TCKN" ardından harf gelmemeli, rakam
# gelebilir (`TC12345678901`, `TCKN12345678901` bağlamlıdır; QA-08). Bağlamsız 11 hane (sipariş
# no vb.) yalnız sağlama tutarsa maskelenir; telefon `0` ile başladığından TCKN deseni zaten almaz.
TCKN_BAGLAM_ONCE: Final = 40
TCKN_BAGLAM_SONRA: Final = 25
_TCKN_BAGLAM: Final = re.compile(
    r"(?i:(?<![\w.])t\.?\s?c\.?(?![^\W\d_])|\btckn(?![^\W\d_])"
    r"|k[iİıI]ml[iİıI]k|vatanda[sşŞ]l[ıiİI]k)"
)


def tckn_baglaminda(metin: str, bas: int, son: int) -> bool:
    """`metin[bas:son]` aralığındaki sayının yakınında TC/kimlik bağlamı var mı."""
    return bool(
        _TCKN_BAGLAM.search(metin[max(0, bas - TCKN_BAGLAM_ONCE) : bas])
        or _TCKN_BAGLAM.search(metin[son : son + TCKN_BAGLAM_SONRA])
    )


def eslesme_gecerli(rec: Recognizer, m: re.Match[str]) -> bool:
    """Tanıyıcı eşleşmesi maskelenmeli mi: doğrulayıcı yoksa ya da tutuyorsa evet; geniş TCKN
    tanıyıcısında sağlama tutmasa da TC/kimlik bağlamı varsa evet (`tckn_baglaminda`)."""
    if rec.validate is None or rec.validate(m.group(0)):
        return True
    return rec is _TCKN_GENIS and tckn_baglaminda(m.string, m.start(), m.end())


# Bayrak açıkken: genişletilmiş IBAN/TCKN + geçidin geri kalan tanıyıcıları (telefon, e-posta).
_TUM_TANIYICILAR: Final[tuple[Recognizer, ...]] = _ZORUNLU_TANIYICILAR + tuple(
    r for r in RECOGNIZERS if r.kind not in ZORUNLU_TURLER
)
# AP yükü maskelemesi (`guard.hazirla._ApOturumu`) aynı geniş kümeyi kullanır (güvenlik Ö-11).
GENIS_TANIYICILAR: Final[tuple[Recognizer, ...]] = _TUM_TANIYICILAR


@dataclass
class AsistanMaskeOturumu(MaskingSession):
    """Asistan mesaj oturumu: bayrak açıkken `MaskingSession`'ın tüm türleri; kapalıyken yalnız
    TCKN (sağlama) ve IBAN (mod-97) maskelenir. Her iki durumda IBAN/TCKN boşluk/tire ayraçlı
    yazımda da tanınır (`_IBAN_GENIS`, `_TCKN_GENIS`).

    Seçimin gerekçesi (bayrak kapalı kurulum):

    - `enabled` bayrağın değeridir (False kalır). `DataTools` maskelemeyi buradan okur: demo
      veritabanı sonuçları (sentetik) ve `result_digest` hesabı eskisi gibi maskesiz kalır;
      geçidin `ai_call` maskeleme farkı da `enabled=false` yazar, sayımlarda yalnız TCKN/IBAN
      görünür.
    - Soru, bağlam ve geçmiş ilk kullanıcı mesajındadır; geçit onu bu oturumla maskeler, model
      yalnız `<<PII_TCKN_n>>` görür. Son çıktı aynı oturumla açılır: kullanıcı kendi yazdığı
      değeri görür, kullanıcıya yer tutucu sızmaz. Yeni araçların sonuçları da
      (`AracSarmalayici`, her zaman `mask_text`) aynı türlerde maskelenir; alıntı doğrulaması
      `unmask` ile çalıştığı için etkilenmez.
    - Saklanan cevap yalnız müşteri verisi kurulumunda yeniden maskelenir (`sonislem.isle`,
      sözlük dalı); geçit çıktıyı zaten açmış olduğundan bu ikinci maskeleme değildir ve aynı
      oturum kullanıldığından değer modelin gördüğü yer tutucunun aynısını alır.
    - Girdideki hazır `<<PII_…>>` dizgisi bayrak açıkken olduğu gibi etkisizleştirilir: model
      çıktısı açılırken oturumdaki gerçek değer başka bir yere taşınamaz.
    """

    def mask_text(self, text: str) -> tuple[str, list[dict[str, str]]]:
        if not text:
            return text, []
        found: list[dict[str, str]] = []
        text = PLACEHOLDER_RE.sub(lambda m: m.group(0).replace("<<", "< <", 1), text)
        for rec in _TUM_TANIYICILAR if self.enabled else _ZORUNLU_TANIYICILAR:

            def repl(m: re.Match[str], rec: Recognizer = rec) -> str:
                value = m.group(0)
                if value in self.allowlist or value.lower() in self.allowlist:
                    return value
                if not eslesme_gecerli(rec, m):
                    return value
                placeholder = self._placeholder(rec.kind, value)
                found.append({"type": rec.kind, "placeholder": placeholder})
                return placeholder

            text = rec.pattern.sub(repl, text)
        return text, found


def maskeleyici(*, enabled: bool | None = None, rules_dir: Path | None = None) -> PiiMasker:
    """`PiiMasker(enabled=TP_PII_MASKING, allowlist=load_pii_allowlist(rules_dir))`."""
    if enabled is None:
        enabled = bool(GatewaySettings().pii_masking)
    return PiiMasker(enabled=enabled, allowlist=load_pii_allowlist(find_rules_dir(rules_dir)))


ZORUNLU_ETIKET: Final = "[{tur} maskelendi]"


def zorunlu_maskele(metin: str, masker: PiiMasker | None = None) -> tuple[str, list[str]]:
    """TCKN/IBAN'ı (zorunlu türler, oturumla aynı geniş tanıyıcılar) KALICI sabit etiketle
    maskeler: `[TCKN maskelendi]`. Oturumsuz kullanım içindir (015 elle case yardımının talimatı:
    çıktı açılmaz, değer iş yüküne de yazılmaz). Allowlist maskeleyicininkidir. Döner: (metin,
    bulunan türler)."""
    if not metin:
        return metin, []
    izinli = (masker or maskeleyici(enabled=False)).allowlist
    turler: list[str] = []
    for rec in _ZORUNLU_TANIYICILAR:

        def repl(m: re.Match[str], rec: Recognizer = rec) -> str:
            deger = m.group(0)
            if deger in izinli or deger.lower() in izinli:
                return deger
            if not eslesme_gecerli(rec, m):
                return deger
            turler.append(rec.kind)
            return ZORUNLU_ETIKET.format(tur=rec.kind)

        metin = rec.pattern.sub(repl, metin)
    return metin, turler


def mesaj_oturumu(masker: PiiMasker | None = None) -> MaskingSession:
    """Mesaj başına tek maskeleme oturumu (TCKN/IBAN her zaman maskeli; sınıf belgesi)."""
    m = masker or maskeleyici()
    return AsistanMaskeOturumu(enabled=bool(m.enabled), allowlist=m.allowlist)
