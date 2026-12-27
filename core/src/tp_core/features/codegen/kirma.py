"""Kırarak doğrulamanın mutasyon seçimi (B22).

Önceden tek mutasyon vardı (`BREAK_CAMPAIGN`): kampanya dışı bir test (ör. giriş) kırık uygulamada
doğal olarak yeşil kalıyor ve yanıltıcı biçimde "zayıf test" sayılıyordu. Artık testin uygulama
alanı, doğruladığı page object metotlarından (`step_mapping.po_metodu`; yoksa test kaynağındaki
metot çağrıları) çıkarılır ve o alana uygun mutasyonlar seçilir:

- `break_campaign`: süreç geneli kampanya kırılması (`BREAK_CAMPAIGN=1`, mevcut davranış);
- diğerleri demo uygulamanın bayi bazlı kodlarıdır (`TP_FAULT=<kod>`; ekilmiş hatalar
  `demo-app/api/src/demoapp_api/faults.py` `KATALOG` + yalnız kırma için `KIRMA_KATALOGU`).

Uygun mutasyon yoksa kırarak doğrulama "uygulanamaz"dır (`not_applicable`): test zayıf sayılmaz.
Ürüne bağlı mutasyonlar (kampanya P-001, fiyat P-004) testin verisine göre de süzülür: testte
hiç geçmeyen ürünü bozan mutasyon denenmez. Testin ürünleri belirlenemiyorsa mutasyon denenir;
yeşil kalırsa "mutasyon etkisiz" sayılır (zayıf değil), yalnız uygulanabilirliği kesin bir
mutasyonda yeşil kalan test zayıftır (`uygulanabilir`).
Metot adları dil bağımsız eşlenir (küçük harf, `_` atılır: `expectLoggedIn` = `expect_logged_in`).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

KAMPANYA = "break_campaign"
# Bir doğrulamada en çok bu kadar kırık koşu yapılır (her biri tek test koşusudur).
MAKS_MUTASYON = 3


@dataclass(frozen=True)
class Mutasyon:
    kod: str
    ad: str
    alan: str


MUTASYONLAR: dict[str, Mutasyon] = {
    m.kod: m
    for m in (
        Mutasyon(KAMPANYA, "Kampanya: bedava adet verilmez (BREAK_CAMPAIGN)", "kampanya"),
        Mutasyon("kampanya_urunu_p002", "Kampanyalı ürün P-002 okunur", "kampanya"),
        Mutasyon("fiyat_p004_31", "P-004 fiyatı 31,00 TL okunur", "fiyat"),
        Mutasyon("min_siparis_1000", "Minimum sipariş tutarı 1.000,00 TL", "minimum sipariş"),
        Mutasyon("min_siparis_500", "Minimum sipariş tutarı 500,00 TL", "minimum sipariş"),
        Mutasyon("giris_hata_mesaji", "Giriş: hatalı giriş mesajı değişir", "giriş"),
        Mutasyon("giris_karsilama_adi", "Giriş: karşılama adı yanlış", "giriş"),
    )
}

# Ürüne bağlı mutasyonların etkilediği ürünler (demo-app `seed.py`/`faults.py`): testte bu
# ürünlerden biri geçmiyorsa mutasyon testin verisine uygulanamaz.
MUTASYON_URUNLERI: dict[str, frozenset[str]] = {
    KAMPANYA: frozenset({"P-001"}),
    "kampanya_urunu_p002": frozenset({"P-001", "P-002"}),
    "fiyat_p004_31": frozenset({"P-004"}),
}
# Veriden bağımsız olarak alanı her durumda bozan mutasyonlar (giriş akışı).
KESIN_MUTASYONLAR = frozenset({"giris_hata_mesaji", "giris_karsilama_adi"})
# Ürün adları (küçük harf; Türkçe/ASCII) → kod: testler ürünü adıyla da seçebilir.
URUN_ADLARI: dict[str, str] = {
    "portakal": "P-001",
    "limonata": "P-002",
    "maden suyu": "P-003",
    "şeftali": "P-004",
    "seftali": "P-004",
    "soğuk çay": "P-004",
    "soguk cay": "P-004",
}
_URUN_KODU = re.compile(r"\bP-\d{3}\b", re.IGNORECASE)

_TUTAR = (KAMPANYA, "fiyat_p004_31")
_MIN = ("min_siparis_1000", "min_siparis_500")

# Doğrulama metodu (normalize) → uygun mutasyonlar (öncelik sırasıyla). Eylem metotları (goto,
# login, addToCart …) ve uygulama kuralına bağlı olmayan doğrulamalar (sayfada olma, adet, boş
# sepet …) bilerek yoktur: onları kıran bir mutasyon tanımlı değil.
METOT_MUTASYONLARI: dict[str, tuple[str, ...]] = {
    "expectfreequantity": (KAMPANYA,),
    "expectdiscount": (KAMPANYA,),
    "expectcampaign": (KAMPANYA, "kampanya_urunu_p002"),
    "expectlinetotal": _TUTAR,
    "expectsubtotal": _TUTAR,
    "expecttotal": _TUTAR,
    "expectconfirmedtotal": _TUTAR,
    "expectordertotalinhistory": _TUTAR,
    "expectproductprice": ("fiyat_p004_31",),
    "expectminorderwarning": _MIN,
    "expectnominorderwarning": _MIN,
    "expectcheckoutdisabled": _MIN,
    "expectcheckoutenabled": _MIN,
    "expectloggedin": ("giris_karsilama_adi",),
    "expectloginerror": ("giris_hata_mesaji",),
    # Uygulama (Appium: Java/Python/C#) ekran nesneleri — Türkçe adlar (`e2e-app*/…/ekranlar`).
    "dogrulabedavaadet": (KAMPANYA,),
    "dogrulaindirim": (KAMPANYA,),
    "dogrulaonaylananindirim": (KAMPANYA,),
    "dogrulakampanya": (KAMPANYA, "kampanya_urunu_p002"),
    "dogrulasatirtoplami": _TUTAR,
    "dogrulaaratoplam": _TUTAR,
    "dogrulatoplam": _TUTAR,
    "dogrulaonaylanantoplam": _TUTAR,
    "dogrulasiparistoplami": _TUTAR,
    "dogrulaonaylanansiparistoplami": _TUTAR,
    "dogrulaurunfiyati": ("fiyat_p004_31",),
    "dogrulaminimumsiparisuyarisi": _MIN,
    "dogrulaminimumsiparisuyarisiyok": _MIN,
    "dogrulaonaypasif": _MIN,
    "dogrulaonayaktif": _MIN,
    "dogrulagirisyapildi": ("giris_karsilama_adi",),
    "dogrulahatamesaji": ("giris_hata_mesaji",),
}

_CAGRI = re.compile(r"\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(")


def normalize(metot: str) -> str:
    return metot.replace("_", "").lower()


def urunler(metinler: Iterable[str]) -> frozenset[str]:
    """Metinlerde (test kaynağı, adım argümanları) geçen demo ürün kodları."""
    bulunan: set[str] = set()
    for metin in metinler:
        bulunan |= {k.upper() for k in _URUN_KODU.findall(metin or "")}
        kucuk = (metin or "").lower()
        bulunan |= {kod for ad_, kod in URUN_ADLARI.items() if ad_ in kucuk}
    return frozenset(bulunan)


def uygulanabilir(kod: str, test_urunleri: frozenset[str]) -> bool | None:
    """Mutasyon testin verisine uygulanır mı? `True` kesin, `False` kesin değil, `None`
    belirlenemedi (ürüne bağlı mutasyon ama testte hiç ürün geçmiyor ya da kurala bağlı)."""
    hedef = MUTASYON_URUNLERI.get(kod)
    if hedef is None:
        return True if kod in KESIN_MUTASYONLAR else None
    if not test_urunleri:
        return None
    return bool(hedef & test_urunleri)


def mutasyon_sec(metotlar: Iterable[str], test_urunleri: frozenset[str] = frozenset()) -> list[str]:
    """Metot adlarından (sıra korunur) uygun mutasyon kodları; tekrarsız, en çok `MAKS_MUTASYON`.

    Önce her metodun ilk (en güçlü) mutasyonu, sonra yedekleri: farklı alanları doğrulayan bir
    testte her alan en az bir kez denenir. Testin verisine kesin uygulanamayanlar
    (`uygulanabilir` → `False`) atlanır."""
    listeler = [
        tuple(
            k
            for k in METOT_MUTASYONLARI.get(normalize(m), ())
            if uygulanabilir(k, test_urunleri) is not False
        )
        for m in metotlar
    ]
    secim: list[str] = []
    derinlik = max((len(x) for x in listeler), default=0)
    for i in range(derinlik):
        for liste in listeler:
            if i < len(liste) and liste[i] not in secim:
                secim.append(liste[i])
    return secim[:MAKS_MUTASYON]


def kaynak_metotlari(icerik: str | None) -> list[str]:
    """Test kaynağındaki metot çağrıları (eşleme kaydı olmayan eski script'ler için yedek)."""
    return _CAGRI.findall(icerik or "")


def script_urunleri(session: Session, script_id: uuid.UUID, icerik: str | None) -> frozenset[str]:
    """Testin verisindeki ürünler: test kaynağı + adım eşlemelerinin argümanları."""
    from tp_core.models import StepMapping

    argumanlar = session.scalars(
        select(StepMapping.argumanlar).where(StepMapping.script_id == script_id)
    ).all()
    return urunler([icerik or "", *(json.dumps(a, ensure_ascii=False) for a in argumanlar)])


def script_mutasyonlari(session: Session, script_id: uuid.UUID, icerik: str | None) -> list[str]:
    """Script'in doğruladığı metotlara göre mutasyonlar: `step_mapping` varsa yalnız ondan, eşleme
    kaydı hiç yoksa (eski script) test kaynağındaki çağrılardan. Testin verisine kesin
    uygulanamayan (testte geçmeyen ürünü bozan) mutasyonlar seçilmez."""
    from tp_core.models import StepMapping

    metotlar = list(
        session.scalars(
            select(StepMapping.po_metodu)
            .where(StepMapping.script_id == script_id)
            .order_by(StepMapping.adim_no)
        ).all()
    )
    test_urunleri = script_urunleri(session, script_id, icerik)
    if metotlar:
        return mutasyon_sec(metotlar, test_urunleri)
    return mutasyon_sec(kaynak_metotlari(icerik), test_urunleri)


def ad(kod: str) -> str:
    m = MUTASYONLAR.get(kod)
    return m.ad if m else kod


def toolchain_secenekleri(kod: str) -> tuple[bool, str | None]:
    """(`break_campaign`, `fault`): kampanya süreç geneli bayrakla, diğerleri `TP_FAULT` ile."""
    return (True, None) if kod == KAMPANYA else (False, kod)
