"""Kırarak doğrulamanın mutasyon seçimi (B22).

Önceden tek mutasyon vardı (`BREAK_CAMPAIGN`): kampanya dışı bir test (ör. giriş) kırık uygulamada
doğal olarak yeşil kalıyor ve yanıltıcı biçimde "zayıf test" sayılıyordu. Artık testin uygulama
alanı, doğruladığı page object metotlarından (`step_mapping.po_metodu`; yoksa test kaynağındaki
metot çağrıları) çıkarılır ve o alana uygun mutasyonlar seçilir:

- `break_campaign`: süreç geneli kampanya kırılması (`BREAK_CAMPAIGN=1`, mevcut davranış);
- diğerleri demo uygulamanın bayi bazlı kodlarıdır (`TP_FAULT=<kod>`; ekilmiş hatalar
  `demo-app/api/src/demoapp_api/faults.py` `KATALOG` + yalnız kırma için `KIRMA_KATALOGU`).

Uygun mutasyon yoksa kırarak doğrulama "uygulanamaz"dır (`not_applicable`): test zayıf sayılmaz.
Metot adları dil bağımsız eşlenir (küçük harf, `_` atılır: `expectLoggedIn` = `expect_logged_in`).
"""

from __future__ import annotations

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
        Mutasyon("giris_hata_mesaji", "Giriş: hatalı parola mesajı değişir", "giriş"),
        Mutasyon("giris_karsilama_adi", "Giriş: karşılama adı yanlış", "giriş"),
    )
}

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


def mutasyon_sec(metotlar: Iterable[str]) -> list[str]:
    """Metot adlarından (sıra korunur) uygun mutasyon kodları; tekrarsız, en çok `MAKS_MUTASYON`.

    Önce her metodun ilk (en güçlü) mutasyonu, sonra yedekleri: farklı alanları doğrulayan bir
    testte her alan en az bir kez denenir."""
    listeler = [METOT_MUTASYONLARI.get(normalize(m), ()) for m in metotlar]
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


def script_mutasyonlari(session: Session, script_id: uuid.UUID, icerik: str | None) -> list[str]:
    """Script'in doğruladığı metotlara göre mutasyonlar: `step_mapping` varsa yalnız ondan, eşleme
    kaydı hiç yoksa (eski script) test kaynağındaki çağrılardan."""
    from tp_core.models import StepMapping

    metotlar = list(
        session.scalars(
            select(StepMapping.po_metodu)
            .where(StepMapping.script_id == script_id)
            .order_by(StepMapping.adim_no)
        ).all()
    )
    if metotlar:
        return mutasyon_sec(metotlar)
    return mutasyon_sec(kaynak_metotlari(icerik))


def ad(kod: str) -> str:
    m = MUTASYONLAR.get(kod)
    return m.ad if m else kod


def toolchain_secenekleri(kod: str) -> tuple[bool, str | None]:
    """(`break_campaign`, `fault`): kampanya süreç geneli bayrakla, diğerleri `TP_FAULT` ile."""
    return (True, None) if kod == KAMPANYA else (False, kod)
