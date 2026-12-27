"""Otomasyon ayarları (`otomasyon_ayari` tablosu; specs/013-sprint-otomasyonu §3.1, K14).

Satır yoksa varsayılan geçerlidir; portal yalnız değişeni yazar. Değerler tiplenmiş okunur:
tabloya elle yazılmış bozuk bir değer varsayılana düşer (otomasyon ayarı hatası akışı durdurmaz).

K14: `jira_tetik.acik` varsayılanı ortama bağlıdır: jira-sim'de açık, gerçek Jira'da kapalı.
"Sim" için iki şart birlikte aranır: yapılandırma simülatörü gösterir (`JiraSettings.is_simulator`,
host adı) VE uç kendini jira-sim olarak tanıtır (`RestJira.simulator_mu`, sim'e özgü `/health`).
Host adına tek başına güvenilmez (localhost tüneli/proxy gerçek Jira'ya çıkabilir); doğrulama
yapılamazsa gerçek sayılır (güvenli taraf: kapalı). Olumlu sonuç `SIM_ONBELLEK_S`, olumsuz
sonuç (doğrulanamadı / hata) yalnız `SIM_NEGATIF_S` önbelleklenir: geç açılan jira-sim kısa
sürede tanınır, her ayar okumasında da ağ çağrısı olmaz. Doğrulama yalnız `acik` satırda
açıkça yoksa yapılır. Varsayılan tabloya **yazılmaz**: `yaz` satıra yalnız açıkça verilmiş
alanları koyar (hesaplanmış geçici `acik` kalıcı olmaz).

Tablo ayrıca tetiğin iç durumunu tutar (`TETIK_TABANI`; API'ye açık değil, `VARSAYILAN`da yok):
tetiğin "başlangıç işareti". `jira_tetik` ayarında `acik` ya da `durum` değişince bu satır silinir,
böylece bir sonraki tur yeniden taban çizgisi kurar (bkz. `jira_tetik.py`).
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from tp_core.audit.session import audit_on_commit
from tp_core.models.otomasyon_feature import OtomasyonAyari
from tp_core.proje import mevcut_pid
from tp_core.workflow.service import Principal

# Otomatik işlerin (onay sonrası kod, Jira tetiği, otomatik case) tek sistem aktörü.
OTOMASYON_AKTORU = Principal(None, "otomasyon", "system", "system")

OTOMATIK_KOD = "otomatik_kod_uretimi"
JIRA_TETIK = "jira_tetik"
# Tetiğin iç durumu (başlangıç işareti); ayar değil, API'ye çıkmaz.
TETIK_TABANI = "jira_tetik.taban"
# Tetik geçmişi kesimi (iç durum): demo tam sıfırlaması anındaki son `requirements.jira_tetik`
# denetim kaydının id'si. Denetim zinciri append-only olduğundan geçmiş silinemez; "Story başına
# son tetik sonucu" yalnız bundan sonraki kayıtları gösterir.
TETIK_GECMIS_KESIMI = "jira_tetik.gecmis_kesimi"

ARALIK_MIN_S = 30
ARALIK_MAX_S = 3600
DURUM_MAX = 100


@dataclass(frozen=True)
class OtomatikKod:
    """Case onaylanınca kod üretimi kuyruğa alınır mı (platform `web`, dil algılanır)."""

    acik: bool = True


@dataclass(frozen=True)
class JiraTetik:
    """Jira durum tetiği: `durum`a gelen story çekilir ve ön incelemeye girer; PO onayı
    geldiğinde (`otomatik_case` açıksa) case üretimi kendiliğinden başlar."""

    acik: bool = False  # gerçek varsayılan ortama bağlı: `varsayilan(JIRA_TETIK)` (K14)
    durum: str = "QA To Do"
    aralik_s: int = 60
    otomatik_case: bool = True


VARSAYILAN: dict[str, Any] = {OTOMATIK_KOD: OtomatikKod(), JIRA_TETIK: JiraTetik()}


SIM_ONBELLEK_S = 300.0
SIM_NEGATIF_S = 30.0
_sim_kilit = threading.Lock()
# base_url → (deger, zaman). Başarısız doğrulama da (False) önbelleklenir ama kısa süre
# (`SIM_NEGATIF_S`): Jira erişilemezken her ayar okuması ağ beklemesin, geç açılan sim de
# 5 dk boyunca "gerçek" sayılmasın.
_sim_onbellek: dict[str, tuple[bool, float]] = {}


def sim_onbellegini_temizle() -> None:
    with _sim_kilit:
        _sim_onbellek.clear()


def _sim_dogrula() -> bool:
    from tp_core.features.requirements import services as req_services

    dogrula = getattr(req_services.jira(), "simulator_mu", None)
    return bool(dogrula()) if callable(dogrula) else False


def jira_sim_mi() -> bool:
    """Bağlı Jira simülatör mü: yapılandırma sim'i gösterir VE uç `/health`'te kendini jira-sim
    olarak tanıtır (önbellekli). Belirlenemezse gerçek sayılır (False)."""
    try:
        from tp_core.integrations.jira import get_jira_settings, oauth_kipi

        ayar = get_jira_settings()
        # Gerçek Jira (token/App ya da OAuth: taban `api.atlassian.com`) burada döner: core-api'de
        # Jira istemcisi kurulmaz, dış çağrı yapılmaz. Yalnız sim adresinde sim'in `/health`'i
        # (önbellekli) sorulur (kod-tur3 QA Y3-Ö1 doğrulaması).
        if not ayar.is_simulator or oauth_kipi(ayar.pid):
            return False
        anahtar = str(ayar.jira_base_url)
    except Exception:
        return False
    simdi = time.monotonic()
    with _sim_kilit:
        kayit = _sim_onbellek.get(anahtar)
        if kayit is not None:
            ttl = SIM_ONBELLEK_S if kayit[0] else SIM_NEGATIF_S
            if simdi - kayit[1] < ttl:
                return kayit[0]
    try:
        deger = _sim_dogrula()
    except Exception:
        deger = False
    with _sim_kilit:
        _sim_onbellek[anahtar] = (deger, simdi)
    return deger


def varsayilan(anahtar: str) -> Any:
    """Satır yokken geçerli değer. `jira_tetik.acik`: sim'de True, gerçek Jira'da False (K14)."""
    if anahtar == JIRA_TETIK:
        return JiraTetik(acik=jira_sim_mi())
    return VARSAYILAN[anahtar]


def _bool(d: dict[str, Any], k: str, v: bool) -> bool:
    x = d.get(k, v)
    return x if isinstance(x, bool) else v


def _parse(anahtar: str, ham: Any) -> Any:
    d = ham if isinstance(ham, dict) else {}
    if anahtar == OTOMATIK_KOD:
        return OtomatikKod(acik=_bool(d, "acik", True))
    v = JiraTetik()
    durum = d.get("durum")
    aralik = d.get("aralik_s")
    acik = d.get("acik")
    return JiraTetik(
        # Sim doğrulaması (ağ) yalnız satırda geçerli `acik` yoksa (K14 varsayılanı).
        acik=acik if isinstance(acik, bool) else jira_sim_mi(),
        durum=durum.strip()
        if isinstance(durum, str) and durum.strip() and len(durum) <= DURUM_MAX
        else v.durum,
        aralik_s=aralik
        if isinstance(aralik, int)
        and not isinstance(aralik, bool)
        and ARALIK_MIN_S <= aralik <= ARALIK_MAX_S
        else v.aralik_s,
        otomatik_case=_bool(d, "otomatik_case", v.otomatik_case),
    )


def _satir(session: Session, anahtar: str) -> OtomasyonAyari | None:
    """Bağlamdaki projenin ayar satırı (PK `(project_id, anahtar)`; ORM proje filtresi)."""
    return session.scalars(
        select(OtomasyonAyari).where(OtomasyonAyari.anahtar == anahtar)
    ).one_or_none()


def oku(session: Session, anahtar: str) -> Any:
    if anahtar not in VARSAYILAN:
        raise KeyError(anahtar)
    satir = _satir(session, anahtar)
    return varsayilan(anahtar) if satir is None else _parse(anahtar, satir.deger)


def otomatik_kod(session: Session) -> OtomatikKod:
    return oku(session, OTOMATIK_KOD)


def jira_tetik(session: Session) -> JiraTetik:
    return oku(session, JIRA_TETIK)


def hepsi(session: Session) -> dict[str, dict[str, Any]]:
    """API/portal görünümü: {anahtar: {...değerler, guncelleyen, guncelleme}}."""
    out: dict[str, dict[str, Any]] = {}
    for anahtar in VARSAYILAN:
        satir = _satir(session, anahtar)
        out[anahtar] = {
            **asdict(oku(session, anahtar)),
            "guncelleyen": satir.guncelleyen if satir else None,
            "guncelleme": satir.guncelleme if satir else None,
        }
    return out


def yaz(session: Session, anahtar: str, deger: Any, aktor: str) -> Any:
    """Doğrulanmış değeri yazar (geçersiz alan ValueError) ve denetime kaydeder.

    Eşzamanlı yazımlar sıralanır: satır yoksa boş değerle eklenir (`ON CONFLICT DO NOTHING`),
    ardından `FOR UPDATE` ile kilitlenip birleştirilir (kayıp güncelleme ve PK yarışı yok).
    Satıra yalnız daha önce açıkça yazılmış ve bu istekte gelen alanlar konur: hesaplanmış
    varsayılan (ör. sim doğrulamasının o anki geçici `acik=False`'u) dondurulmaz.
    `jira_tetik`te `acik`/`durum` değişirse tetiğin başlangıç işareti silinir (yeni taban).
    """
    if anahtar not in VARSAYILAN:
        raise KeyError(anahtar)
    if not isinstance(deger, dict):
        raise ValueError("ayar değeri nesne olmalı")
    session.flush()
    session.execute(
        pg_insert(OtomasyonAyari)
        .values(project_id=mevcut_pid(), anahtar=anahtar, deger={}, guncelleyen=aktor)
        .on_conflict_do_nothing(index_elements=["project_id", "anahtar"])
    )
    satir = session.scalars(
        select(OtomasyonAyari)
        .where(OtomasyonAyari.anahtar == anahtar)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    onceki = _parse(anahtar, satir.deger)
    birlesik = {**asdict(onceki), **deger}
    yeni = _parse(anahtar, birlesik)
    if asdict(yeni) != birlesik:
        hatali = sorted(k for k in birlesik if asdict(yeni).get(k, object()) != birlesik[k])
        raise ValueError("geçersiz ayar alanı: " + ", ".join(hatali))
    ham = satir.deger if isinstance(satir.deger, dict) else {}
    satir.deger = {k: v for k, v in asdict(yeni).items() if k in ham or k in deger}
    satir.guncelleyen = aktor
    if anahtar == JIRA_TETIK and (onceki.acik != yeni.acik or onceki.durum != yeni.durum):
        session.execute(delete(OtomasyonAyari).where(OtomasyonAyari.anahtar == TETIK_TABANI))
    session.flush()
    audit_on_commit(
        session, aktor, "otomasyon.ayar", f"ayar:{anahtar}",
        {"onceki": asdict(onceki), "yeni": asdict(yeni)},
    )  # fmt: skip
    return yeni


# ------------------------------------------------------------- Home kayıt eşlemesi (B26)

# Home ayar kaydında (`settings/registry/tp.yaml`, `legacy_db: otomasyon_ayari[...]`) bu ayarların
# `tp.*` karşılıkları da tanımlı ve Ayarlar ekranında (`GET /settings`) görünüyor. TP bu Home
# değerlerini HİÇBİR YERDE okumaz: etkili değer yalnız `otomasyon_ayari` tablosudur (worker, tetik,
# otomatik kod). Tek doğruluk kaynağı ilkesiyle Ayarlar ekranı bu anahtarlarda Home değerini değil
# buradaki etkili değeri gösterir, düzenlemeyi Otomasyon ekranına bırakır; `PUT /settings` bu
# anahtarları reddeder (Home'a etkisiz, yanıltıcı değer yazılmaz).
HOME_ANAHTARLARI: dict[str, tuple[str, str]] = {
    "tp.automation.auto_codegen": (OTOMATIK_KOD, "acik"),
    "tp.jira.trigger_enabled": (JIRA_TETIK, "acik"),
    "tp.jira.trigger_status": (JIRA_TETIK, "durum"),
    "tp.jira.trigger_interval_s": (JIRA_TETIK, "aralik_s"),
    "tp.jira.trigger_auto_case": (JIRA_TETIK, "otomatik_case"),
}
OTOMASYON_EKRANI = "/otomasyon"


def home_karsiliklari(session: Session) -> dict[str, Any]:
    """`HOME_ANAHTARLARI` tam anahtarı → etkili değer (`otomasyon_ayari`, yoksa varsayılan)."""
    okunan: dict[str, Any] = {}
    out: dict[str, Any] = {}
    for tam, (anahtar, alan) in HOME_ANAHTARLARI.items():
        if anahtar not in okunan:
            okunan[anahtar] = asdict(oku(session, anahtar))
        out[tam] = okunan[anahtar][alan]
    return out


# ------------------------------------------------------------- demo ortamı (K20, K23)

# Demo provası (Demo-B) kodu "Kod üret" düğmesiyle yürütür; kayıtlı model yanıtları bu akışa
# göredir. Bu yüzden demo sıfırlama yolları (seed / make reset / POST /demo/reset) onay sonrası
# otomatik kodu kapatır — K23: yalnız demo ortamında (doğrulanmış Jira sim'i ya da model kipi
# REPLAY). Gerçek Jira'lı, canlı modelli kurulumda ürün varsayılanı (`OtomatikKod.acik=True`)
# korunur, satıra dokunulmaz.
DEMO_DEGERLERI: dict[str, dict[str, Any]] = {OTOMATIK_KOD: {"acik": False}}


def model_kipi(session: Session) -> str | None:
    """Etkin model kipi (`live` | `replay` | `record`) ya da None (bilinmiyor).

    Tek kaynak `gateway.kip.uretim_kipi` (kod üretimi de aynısını kullanır): core-api model
    anahtarını görmez; `auto` kipte core-worker'ın bu projeye ait açılış bildirimi okunur.
    `session` geriye uyumluluk için (okuma kendi kısa bağlantısıyla; bulunan bildirim
    `TP_MODEL_KIPI_ONBELLEK_S` süresince önbellekte)."""
    del session
    from tp_core.gateway.kip import uretim_kipi

    return uretim_kipi()


def ortam(session: Session) -> dict[str, Any]:
    """`GET /automation-settings` → `ortam`: portalın REPLAY uyarısı (K23) ve demo ayrımı.

    `{model_kipi: "live"|"replay"|"record"|null, replay: bool, jira_sim: bool,
    demo_ortami: bool}`; `demo_ortami` = `jira_sim or replay` (seed/reset otomatik kodu kapatır).
    """
    kip = model_kipi(session)
    sim = jira_sim_mi()
    return {
        "model_kipi": kip,
        "replay": kip == "replay",
        "jira_sim": sim,
        "demo_ortami": sim or kip == "replay",
    }


def demo_ortami_mi(session: Session) -> bool:
    """K23: doğrulanmış Jira sim'i ya da model kipi REPLAY."""
    return jira_sim_mi() or model_kipi(session) == "replay"


def demo_ayarlarini_yaz(session: Session, aktor: str, *, yalniz_yoksa: bool = False) -> dict:
    """Demo değerlerini denetimli yazar (`otomasyon.ayar`, aktör `aktor`). Değer zaten demo
    değeriyse yazmaz (denetim kirlenmez). `yalniz_yoksa`: satır varsa (biri ayarı bilerek
    değiştirmiş) dokunmaz — `make seed` yeniden koşunca kullanıcı kararını ezmesin. K23: demo
    ortamı değilse (gerçek Jira + REPLAY dışı kip) hiçbir şey yazmaz.
    Dönen: `{anahtar: "yazildi"|"zaten"|"korundu"|"gercek_ortam"}`."""
    if not demo_ortami_mi(session):
        return dict.fromkeys(DEMO_DEGERLERI, "gercek_ortam")
    out: dict[str, str] = {}
    for anahtar, deger in DEMO_DEGERLERI.items():
        satir = _satir(session, anahtar)
        if satir is not None and yalniz_yoksa:
            out[anahtar] = "korundu"
            continue
        mevcut = asdict(oku(session, anahtar))
        if satir is not None and {**mevcut, **deger} == mevcut:
            out[anahtar] = "zaten"
            continue
        yaz(session, anahtar, deger, aktor)
        out[anahtar] = "yazildi"
    return out


# ------------------------------------------------------------- tetik başlangıç işareti


def tetik_tabani(session: Session) -> dict[str, Any] | None:
    """Tetiğin başlangıç işareti (`{durum, zaman}`) ya da None (taban kurulmamış)."""
    satir = _satir(session, TETIK_TABANI)
    return satir.deger if satir is not None and isinstance(satir.deger, dict) else None


def tetik_gecmis_kesimi(session: Session) -> int:
    """Tetik geçmişi kesimi (audit id; yoksa 0): `durum_ozeti` yalnız `id > kesim` gösterir."""
    satir = _satir(session, TETIK_GECMIS_KESIMI)
    deger = satir.deger if satir is not None and isinstance(satir.deger, dict) else {}
    try:
        return int(deger.get("audit_id") or 0)
    except (TypeError, ValueError):
        return 0


def tetik_tabani_yaz(
    session: Session, durum: str, zaman: Any, bekleyen_isaret: list[str] | None = None
) -> None:
    """Başlangıç işaretini yazar. `bekleyen_isaret`: taban turunda işaretlenemeyen story'ler
    (sonraki turlarda "giren" sayılmaz, yalnız işaretleme yeniden denenir; `jira_tetik.py`)."""
    deger: dict[str, Any] = {
        "durum": durum,
        "zaman": zaman.isoformat() if hasattr(zaman, "isoformat") else zaman,
    }
    if bekleyen_isaret:
        deger["bekleyen_isaret"] = sorted(set(bekleyen_isaret))
    session.execute(
        pg_insert(OtomasyonAyari)
        .values(
            project_id=mevcut_pid(), anahtar=TETIK_TABANI, deger=deger, guncelleyen="jira-tetik"
        )
        .on_conflict_do_update(index_elements=["project_id", "anahtar"], set_={"deger": deger})
    )


def tetik_tabani_bekleyen_yaz(session: Session, durum: str, bekleyen_isaret: list[str]) -> None:
    """Var olan işaretin bekleyen listesini günceller. İşaret bu arada silinmiş ya da başka
    duruma kurulmuşsa (ayar değişti) hiçbir şey yapmaz: silinen işaret diriltilmez."""
    satir = session.scalars(
        select(OtomasyonAyari).where(OtomasyonAyari.anahtar == TETIK_TABANI).with_for_update()
    ).one_or_none()
    if satir is None or not isinstance(satir.deger, dict) or satir.deger.get("durum") != durum:
        return
    deger = {k: v for k, v in satir.deger.items() if k != "bekleyen_isaret"}
    if bekleyen_isaret:
        deger["bekleyen_isaret"] = sorted(set(bekleyen_isaret))
    satir.deger = deger
