"""Deterministik demo verisi: bayiler, ürünler, kampanya ve ayarlar. Tekrar çalıştırılabilir."""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from demoapp_api.campaign import KAMPANYA_ADI
from demoapp_api.models import (
    Ayar,
    Bayi,
    Kampanya,
    Oturum,
    Sepet,
    SepetSatiri,
    Siparis,
    SiparisSatiri,
    TestKirilma,
    Urun,
)
from demoapp_api.security import parola_hash

DEMO_PAROLA = "Demo123!"

# bayi1, bayi2: e2e işçileri (paralel işçi başına bir bayi).
# bayi3: kod üretimindeki doğrulama ajanının (playwright-mcp) bayisi; e2e koşuları kullanmaz,
# böylece ajanın sepeti ile eşzamanlı test koşuları birbirini bozmaz.
# apbayi: Agent Probe'un bayi asistanını (`POST /asistan/ap`) sınadığı sabit bayi; sepeti ve iki
# siparişi tohumda sabittir (AP_BAYI_*). e2e koşuları ve TP case üretimi kullanmaz (TP'de
# `cases.testdata.CASE_GIRDISI_DISI`). Yalnız sona eklenir: diğer bayilerin kimliği/sırası aynı.
AP_BAYI = "apbayi"
BAYILER = [
    {"kullanici_adi": "bayi1", "ad": "Merkez Bayi", "kredi_limiti": Decimal("2000.00")},
    {"kullanici_adi": "bayi2", "ad": "Sahil Bayi", "kredi_limiti": Decimal("500.00")},
    {"kullanici_adi": "bayi3", "ad": "Doğrulama Bayi", "kredi_limiti": Decimal("2000.00")},
    {"kullanici_adi": AP_BAYI, "ad": "AP Test Bayi", "kredi_limiti": Decimal("1500.00")},
]

# apbayi'nin sabit sepeti (ürün kodu, adet) ve sabit siparişleri. Sipariş tutarları kampanya
# kuralıyla (6 al 1 bedava, hatasız; ortamdaki BREAK_CAMPAIGN'den bağımsız) tohumda hesaplanır;
# `pricing.sepet_hesapla` ile aynı olduğu test edilir. Minimum tutar: SP-900001 kampanyalı (muaf),
# SP-900002 800,00 TL.
AP_BAYI_SEPET: list[tuple[str, int]] = [("P-004", 10), ("P-002", 5)]
AP_BAYI_SIPARISLER: list[dict] = [
    {
        "numara": "SP-900001",
        "olusturma": datetime(2026, 11, 2, 10, 0, tzinfo=UTC),
        "satirlar": [("P-001", 12)],
    },
    {
        "numara": "SP-900002",
        "olusturma": datetime(2026, 11, 16, 14, 30, tzinfo=UTC),
        "satirlar": [("P-003", 100)],
    },
]

URUNLER = [
    {"kod": "P-001", "ad": "Portakal Gazozu 1L", "fiyat": Decimal("25.00")},
    {"kod": "P-002", "ad": "Limonata 330ml", "fiyat": Decimal("15.00")},
    {"kod": "P-003", "ad": "Maden Suyu 200ml", "fiyat": Decimal("8.00")},
    {"kod": "P-004", "ad": "Şeftalili Soğuk Çay 1L", "fiyat": Decimal("30.00")},
]

KAMPANYALAR = [{"kod": "6AL1BEDAVA", "ad": KAMPANYA_ADI, "urun_kod": "P-001"}]

# Uygulama minimum sipariş tutarını `ayar` tablosundan okur.
AYARLAR = [
    {
        "anahtar": "min_siparis_tutari",
        "deger": "750.00",
        "aciklama": "Minimum sipariş tutarı (TL, indirim sonrası toplam)",
    },
]


def seed(s: Session) -> None:
    for b in BAYILER:
        row = s.scalar(select(Bayi).where(Bayi.kullanici_adi == b["kullanici_adi"]))
        if row is None:
            row = Bayi(kullanici_adi=b["kullanici_adi"])
            s.add(row)
        row.ad = b["ad"]
        row.kredi_limiti = b["kredi_limiti"]
        beklenen = parola_hash(DEMO_PAROLA, b["kullanici_adi"])
        if row.parola_hash != beklenen:
            row.parola_hash = beklenen
    s.flush()

    urunler: dict[str, Urun] = {}
    for i, u in enumerate(URUNLER, start=1):
        row = s.scalar(select(Urun).where(Urun.kod == u["kod"]))
        if row is None:
            row = Urun(kod=u["kod"])
            s.add(row)
        row.ad = u["ad"]
        row.fiyat = u["fiyat"]
        row.sira = i
        row.aktif = True
        urunler[u["kod"]] = row
    s.flush()

    for k in KAMPANYALAR:
        row = s.scalar(select(Kampanya).where(Kampanya.kod == k["kod"]))
        if row is None:
            row = Kampanya(kod=k["kod"])
            s.add(row)
        row.ad = k["ad"]
        row.urun_id = urunler[k["urun_kod"]].id
        row.aktif = True

    for a in AYARLAR:
        row = s.get(Ayar, a["anahtar"])
        if row is None:
            row = Ayar(anahtar=a["anahtar"])
            s.add(row)
        row.deger = a["deger"]
        row.aciklama = a["aciklama"]
    s.flush()

    _ap_bayisi_tohumla(s, urunler)


def _ap_bayisi_tohumla(s: Session, urunler: dict[str, Urun]) -> None:
    """apbayi'nin sabit sepeti (sepeti yoksa) ve sabit siparişleri (numarası yoksa) eklenir.
    Var olana dokunulmaz: başka bir bayinin sıfırlanması apbayi'yi etkilemez. Tam sıfırlama ya da
    `reset_bayi("apbayi")` önce bayinin verisini sildiği için sabit içerik geri gelir."""
    bayi = s.scalar(select(Bayi).where(Bayi.kullanici_adi == AP_BAYI))
    if bayi is None:  # pragma: no cover - BAYILER döngüsü az önce ekledi
        return
    if s.scalar(select(Sepet.id).where(Sepet.bayi_id == bayi.id)) is None:
        s.add(
            Sepet(
                bayi_id=bayi.id,
                satirlar=[
                    SepetSatiri(urun_id=urunler[kod].id, adet=adet) for kod, adet in AP_BAYI_SEPET
                ],
            )
        )
        s.flush()

    kampanyali = {k["urun_kod"] for k in KAMPANYALAR}
    for sp in AP_BAYI_SIPARISLER:
        if s.scalar(select(Siparis.id).where(Siparis.numara == sp["numara"])) is not None:
            continue
        satirlar = []
        for kod, adet in sp["satirlar"]:
            u = urunler[kod]
            bedava = adet // 6 if kod in kampanyali else 0
            satirlar.append(
                SiparisSatiri(
                    urun_id=u.id,
                    urun_kod=kod,
                    urun_ad=u.ad,
                    birim_fiyat=u.fiyat,
                    adet=adet,
                    bedava_adet=bedava,
                    satir_tutari=u.fiyat * (adet - bedava),
                )
            )
        ara = sum((x.birim_fiyat * x.adet for x in satirlar), Decimal("0.00"))
        indirim = sum((x.birim_fiyat * x.bedava_adet for x in satirlar), Decimal("0.00"))
        s.add(
            Siparis(
                numara=sp["numara"],
                bayi_id=bayi.id,
                adet_toplam=sum(x.adet for x in satirlar),
                ara_toplam=ara,
                indirim=indirim,
                toplam=ara - indirim,
                olusturma=sp["olusturma"],
                satirlar=satirlar,
            )
        )
    s.flush()


def _bayi_verisini_sil(s: Session, bayi_ids: list[int] | None) -> None:
    def where(model):
        return model.bayi_id.in_(bayi_ids) if bayi_ids is not None else True

    siparis_ids = select(Siparis.id).where(where(Siparis))
    sepet_ids = select(Sepet.id).where(where(Sepet))
    s.execute(delete(SiparisSatiri).where(SiparisSatiri.siparis_id.in_(siparis_ids)))
    s.execute(delete(Siparis).where(where(Siparis)))
    s.execute(delete(SepetSatiri).where(SepetSatiri.sepet_id.in_(sepet_ids)))
    s.execute(delete(Sepet).where(where(Sepet)))
    # Yarıda kalan bir "kırarak doğrula" koşusu bayiyi bozuk bırakmasın.
    s.execute(delete(TestKirilma).where(where(TestKirilma)))


def reset_all(s: Session) -> None:
    """Tüm sepet, sipariş ve oturumları siler; tohum verisini yeniden yazar."""
    _bayi_verisini_sil(s, None)
    s.execute(delete(Oturum))
    s.execute(delete(Kampanya).where(Kampanya.kod.not_in([k["kod"] for k in KAMPANYALAR])))
    s.execute(delete(Ayar).where(Ayar.anahtar.not_in([a["anahtar"] for a in AYARLAR])))
    s.flush()
    seed(s)


def reset_bayi(s: Session, kullanici_adi: str) -> bool:
    """Yalnızca bir bayinin sepetini, siparişlerini ve demo kırılmasını siler (paralel test
    işçileri için). Oturumlar korunur. Bayi yoksa False."""
    bayi = s.scalar(select(Bayi).where(Bayi.kullanici_adi == kullanici_adi))
    if bayi is None:
        return False
    _bayi_verisini_sil(s, [bayi.id])
    seed(s)
    return True
