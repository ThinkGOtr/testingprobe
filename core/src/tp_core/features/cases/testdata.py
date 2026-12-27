"""Case üretimine giden "Test verisi" bloğu (rules/prompts/case-generation.md "Input").

Prompt modele "test verisi, sayı ve mesaj uydurma" der (`_guardrails.md`). Bu yüzden somut kullanıcı
adı, bayi adı, ürün kodu/adı/fiyatı, kredi limiti, minimum tutar ve buton etiketleri girdide
bulunmalıdır; aksi hâlde canlı bir model ya tutarları atlar (Faz 3 `expects` değerleri onaylı case
metninde olmaz) ya da uydurur. Golden'lar bu değerlerle elle yazıldı; blok aynı değerleri
deterministik olarak verir.

Kaynaklar:
- `demoapp_ro` (salt okuma; `DEMOAPP_RO_DATABASE_URL` ya da `TP_RO_DB_*`; sorgular PostgreSQL
  ile yazılır, `ro_baglanti.sabit_sql` hedef lehçeye çevirir): `urun` (kod, ad, fiyat), aktif
  `kampanya`,
  `ayar` (ör. `min_siparis_tutari`), `bayi` (kullanıcı adı, ad, kredi limiti). Parola kolonu bu
  rolde hiç okunamaz.
- Sabit kısım (docs/DEMO-VERISI.md, bağlayıcı demo verisi): test kullanıcılarının ortak demo
  parolası ve arayüzdeki sabit etiketler (demo-app/web).

Blok ayrı bir güvenilmeyen veri bloğunda gider (kaynak `testdata:demo-app`, tür `data`): içerik
veritabanından gelir (§5), talimat taşıyamaz. Golden `input_match` yalnızca `jira:` kaynağını
okuduğundan replay eşleşmesi değişmez; aynı veritabanı aynı metni üretir (sıralı sorgular).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

KAYNAK = "testdata:demo-app"
# Demo dışı projelerin genel (katalogdan) bloğu.
KAYNAK_GENEL = "testdata:katalog"
VERITABANI_YOK = "Veritabanı okunamadı"
# docs/DEMO-VERISI.md: "bayi1 / Demo123!", "bayi2 / Demo123!" (yerel demo; gerçek kimlik değil).
DEMO_PAROLA = "Demo123!"
# demo-app/web arayüzündeki sabit etiketler (LoginPage, CatalogPage, CartPage, Layout).
UI_ETIKETLERI: tuple[str, ...] = (
    "Giriş yap",
    "Katalog",
    "Sepete ekle",
    "Sepetim",
    "Siparişi onayla",
    "Siparişlerim",
    "Siparişlerime git",
    "Çıkış yap",
)

# Case üretiminin (ve test verisi kataloğundan kurulan model girdisi bloğunun) hiç görmediği demo
# bayileri: bayi3 doğrulama ajanının (e2e fixture'ları reddeder), apbayi Agent Probe'un bayi
# asistanı servis ucunun bayisidir (demo-app seed `AP_BAYI`). Case'e girerlerse üretilen testler bu
# bayilerin sabit/paylaşılan verisini bozar. Liste `SORGULAR["bayi"]`'de SQL'de, `build_text` ve
# `testveri.service.blok_metni`'nde satır süzgecinde uygulanır: model girdisi bayt bayt aynı kalır
# (REPLAY golden'ları, eval setleri). Yeni bir özel bayi buraya eklenir.
CASE_GIRDISI_DISI: tuple[str, ...] = ("apbayi", "bayi3")


def case_girdisi_disi_mi(kullanici_adi: object) -> bool:
    """Bu kullanıcı adı case üretiminin model girdisine girmez mi (büyük/küçük harf ve boşluk
    duyarsız)."""
    return str(kullanici_adi or "").strip().lower() in CASE_GIRDISI_DISI


SORGULAR: dict[str, str] = {
    "urun": "SELECT kod, ad, fiyat FROM urun WHERE aktif ORDER BY sira, kod",
    "kampanya": (
        "SELECT kampanya.kod, kampanya.ad, urun.kod AS urun_kodu FROM kampanya JOIN urun ON "
        "urun.id = kampanya.urun_id WHERE kampanya.aktif ORDER BY kampanya.kod"
    ),
    "ayar": "SELECT anahtar, deger FROM ayar ORDER BY anahtar",
    # CASE_GIRDISI_DISI bayileri (bayi3, apbayi) case'lere girmez.
    "bayi": (
        "SELECT kullanici_adi, ad, kredi_limiti FROM bayi WHERE kullanici_adi NOT IN ("
        + ", ".join(f"'{k}'" for k in CASE_GIRDISI_DISI)
        + ") ORDER BY kullanici_adi"
    ),
}

Sorgu = Callable[[str], Sequence[Sequence[Any]]]


def tl(deger: Any) -> str:
    """Tutar biçimi (tr-TR, iki ondalık): ``Decimal("1250")`` → ``1.250,00 TL``."""
    try:
        d = Decimal(str(deger)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return str(deger)
    tam, _, kusur = f"{d:,.2f}".partition(".")
    return f"{tam.replace(',', '.')},{kusur} TL"


def _tutar_mi(anahtar: str) -> bool:
    return any(p in anahtar for p in ("tutar", "limit", "fiyat"))


def build_text(sorgu: Sorgu | None, parola: str = DEMO_PAROLA) -> str:
    """Bloğun metni. `sorgu` None ya da hata verirse veritabanı kısmı yok sayılır (not düşülür).

    `parola`: parola yerine basılacak metin (IDE kanalında atıf `{veri:ortak.demo_parola}`)."""
    satirlar: list[str] = ["Test verisi (demo uygulaması):"]
    veri: dict[str, Sequence[Sequence[Any]]] = {}
    if sorgu is not None:
        try:
            veri = {ad: sorgu(sql) for ad, sql in SORGULAR.items()}
        except Exception as exc:  # veritabanı yoksa üretim yine çalışır
            log.warning("Test verisi okunamadı: %s", exc)
            veri = {}
    if veri:
        satirlar.append("Test kullanıcıları (bayi):")
        for kullanici, ad, limit in veri["bayi"]:
            if case_girdisi_disi_mi(kullanici):  # sorgu süzmese de (ör. eski kaynak sorgusu)
                continue
            satirlar.append(f'- {kullanici} / {parola} — bayi adı "{ad}", kredi limiti {tl(limit)}')
        satirlar.append("Ürünler (kod · ad · birim fiyat):")
        for kod, ad, fiyat in veri["urun"]:
            satirlar.append(f'- {kod} · "{ad}" · {tl(fiyat)}')
        satirlar.append("Aktif kampanyalar:")
        satirlar += [f'- "{ad}" ({kod}) — ürün {urun}' for kod, ad, urun in veri["kampanya"]] or [
            "- yok"
        ]
        satirlar.append("Uygulama ayarları:")
        for anahtar, deger in veri["ayar"]:
            ek = f" ({tl(deger)})" if _tutar_mi(str(anahtar)) else ""
            satirlar.append(f"- {anahtar} = {deger}{ek}")
    else:
        satirlar.append(
            f"- {VERITABANI_YOK}; yalnızca sabit bilgiler. Test kullanıcılarının parolası: {parola}"
        )
    satirlar.append("Arayüz etiketleri: " + ", ".join(f'"{e}"' for e in UI_ETIKETLERI))
    satirlar.append("Tutar biçimi: 1.250,00 TL (tr-TR, iki ondalık).")
    return "\n".join(satirlar)


def demo_db_query() -> Sorgu | None:
    """Salt okuma veritabanı yapılandırılmışsa (`DEMOAPP_RO_DATABASE_URL` ya da `TP_RO_DB_*`)
    sorgu fonksiyonu (core-worker). `SORGULAR` PostgreSQL ile yazılıdır; hedef lehçeye çevrilir."""
    from tp_core.features.requirements.services import demo_db_ayarlardan
    from tp_core.features.requirements.settings import get_requirements_settings

    if not get_requirements_settings().ro_yapilandirildi():
        return None
    db = demo_db_ayarlardan()
    return lambda sql: db.query(sql, kaynak_lehce="postgres").rows


_sorgu_fabrikasi: Callable[[], Sorgu | None] = demo_db_query


def set_query_factory(fabrika: Callable[[], Sorgu | None] | None) -> None:
    """Testler için (None → `DEMOAPP_RO_DATABASE_URL`)."""
    global _sorgu_fabrikasi
    _sorgu_fabrikasi = fabrika or demo_db_query


def model_kipi() -> str | None:
    """Model çağrılarının etkin kipi (`live` | `replay` | `record`); bilinmiyorsa None.

    `gateway.kip.uretim_kipi`: core-api'de `auto` worker bildiriminden çözülür (B1)."""
    try:
        from tp_core.gateway.kip import uretim_kipi

        return uretim_kipi()
    except Exception as exc:  # pragma: no cover - yapılandırma okunamazsa eski yol
        log.warning("Model kipi okunamadı: %s", type(exc).__name__)
        return None


def block(session: Session | None = None) -> str:
    """Modele giden güvenilmeyen veri bloğu (kaynak `testdata:demo-app`).

    Demo dışı projede (bağlamdaki proje varsayılan proje değilse) blok her kipte **katalogdan
    genel biçimde** kurulur (kaynak `testdata:katalog`; grup başlıkları + `anahtar = değer`;
    `testveri.service.genel_blok_metni`); demo DB'si ve demo sabitleri hiç kullanılmaz.
    `session` verilmezse kısa bir okuma oturumu açılır.

    K17 (specs/013 §9): model kipi `live`/`record` ve `session` verilmişse blok **test verisi
    kataloğundan** kurulur (yeni kayıtlar ve değişen değerler dahil; biçim DB bloğuyla aynı
    kurallar). `replay`'de (ve katalog kurulamazsa) bugünkü demo DB bloğu kullanılır: REPLAY
    girdileri / golden'lar değişmez.
    """
    from tp_core.gateway import wrap_untrusted

    if not _demo_projesi():
        return wrap_untrusted(_genel_metin(session), source=KAYNAK_GENEL, kind="data")
    if session is not None and model_kipi() in ("live", "record"):
        katalogdan = _katalog_metni(session)
        if katalogdan is not None:
            return wrap_untrusted(katalogdan, source=KAYNAK, kind="data")
        log.warning("Test verisi bloğu katalogdan kurulamadı; model girdisi demo DB'den")
    try:
        sorgu = _sorgu_fabrikasi()
    except Exception as exc:
        log.warning("Test verisi kaynağı açılamadı: %s", exc)
        sorgu = None
    return wrap_untrusted(build_text(sorgu), source=KAYNAK, kind="data")


IDE_PAROLA_ATFI = "{veri:ortak.demo_parola}"


def ide_block(session: Session) -> str:
    """IDE/MCP kanalının (`get_requirement`) test verisi bloğu (K17 netleştirme, güvenlik #3).

    Bu kanalda REPLAY yok: model kipinden bağımsız olarak **her zaman katalogdan** kurulur.
    Gizli değerler (parola dahil) çözülmüş değil **atıf** olarak verilir: blok API yanıtıyla IDE
    token sahibine döner; IDE taslağı atfı yazar, sunucu çözer. Katalog kurulamazsa DB bloğu,
    parola yine atıfla; son olarak bilinen gizli değerler maskelenir.
    """
    from tp_core.gateway import wrap_untrusted

    if not _demo_projesi():
        return wrap_untrusted(_genel_metin(session), source=KAYNAK_GENEL, kind="data")
    metin = _katalog_metni(session, gizli_atif=True)
    if metin is None:
        log.warning("IDE test verisi bloğu katalogdan kurulamadı; demo DB'den (parola atıfla)")
        try:
            sorgu = _sorgu_fabrikasi()
        except Exception as exc:
            log.warning("Test verisi kaynağı açılamadı: %s", exc)
            sorgu = None
        metin = build_text(sorgu, parola=IDE_PAROLA_ATFI)
    try:
        from tp_core.features.testveri.atif import maskele
        from tp_core.features.testveri.service import gizli_degerler

        metin = maskele(metin, gizli_degerler(session))
    except Exception as exc:  # pragma: no cover - katalog okunamazsa parola zaten atıf
        log.warning("IDE test verisi bloğu maskelenemedi: %s", type(exc).__name__)
    return wrap_untrusted(metin, source=KAYNAK, kind="data")


def _katalog_metni(session: Session, *, gizli_atif: bool = False) -> str | None:
    from tp_core.features.testveri.service import blok_metni

    try:
        return blok_metni(session, gizli_atif=gizli_atif)
    except Exception as exc:  # katalog okunamazsa model girdisi eski yoldan
        log.warning("Test verisi bloğu katalogdan kurulamadı: %s", exc)
        return None


def _demo_projesi() -> bool:
    from tp_core.features.testveri.service import demo_projesi_mi

    return demo_projesi_mi()


def _genel_metin(session: Session | None) -> str:
    """Demo dışı projenin genel bloğu; katalog okunamazsa boş katalog metni (demo verisi değil)."""
    from tp_core.features.testveri.service import GENEL_BASLIK, genel_blok_metni

    try:
        if session is not None:
            return genel_blok_metni(session)
        from tp_core.models import session_scope

        with session_scope() as s:
            return genel_blok_metni(s)
    except Exception as exc:
        log.warning("Test verisi bloğu katalogdan kurulamadı: %s", type(exc).__name__)
        return GENEL_BASLIK + "\n- Katalog okunamadı; test verisi yok."
