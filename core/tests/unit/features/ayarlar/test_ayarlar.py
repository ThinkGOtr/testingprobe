"""AP-ÜRÜNLEŞTİRME G7 — portal Ayarlar: yalnız `tp.*` kullanıcı adına (`PATCH /v1/config` +
`X-Aiprobe-User-Token`, `POST /v1/ctx-token`); ortak gruplar salt okunur kart ("AI Probe'da
düzenle →"); Home hataları anlaşılır iletilir; ürün SA'sıyla kullanıcı token'sız yazma yok."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.unit.home_config.sahte_home import HOME, SahteHome, ornek_yanit
from tp_core.home_config import durum, urun_ayari
from tp_core.home_config import yukleyici as y

PAROLA = "Parola-123!"
PID = "test-a"

SEMA: dict[str, Any] = {
    "product": "tp",
    "groups": {
        "automation": {"label": {"tr": "Otomasyon"}, "order": 130},
        "assistant": {"label": {"tr": "Asistan"}, "order": 350},
    },
    "keys": [
        {"full_key": "tp.assistant.model_mode", "type": "enum", "enum": ["live", "off"],
         "group": "assistant", "label": {"tr": "Asistanda model"}, "editable_in_product": True},
        {"full_key": "tp.ci.nightly_hour", "type": "int", "group": "automation",
         "label": {"tr": "Gece koşusu saati"}, "editable_in_product": True},
        {"full_key": "tp.llm.azure_api_key", "type": "secret", "group": "automation",
         "label": {"tr": "Azure anahtarı"}, "editable_in_product": True},
        {"full_key": "tp.jira.site_url", "type": "url", "group": "jira", "connection": "jira",
         "label": {"tr": "Jira site adresi"}, "editable_in_product": False,
         "home_section": "connections"},
        {"full_key": "project.jira.project_key", "type": "string", "group": "jira",
         "label": {"tr": "Jira proje anahtarı"}, "editable_in_product": False,
         "home_section": "resources"},
        {"full_key": "project.env.db.password", "type": "secret", "group": "env",
         "label": {"tr": "DB parolası"}, "editable_in_product": False,
         "home_section": "environments"},
        # Canlı duman 2 K-10: kayıtta gizli, Home'un türettiği accountId listesi ekranda görünmez.
        {"full_key": "tp.jira.mentions.admin", "type": "list", "group": "jira", "hidden": True,
         "readonly": True, "label": {"tr": "Jira'da anılacak kişiler: Yönetici"},
         "editable_in_product": False},
    ],
    "aliases": {"tp.jira.project_key": "project.jira.project_key"},
    "home_links": {
        "resources": "https://home.example.test/projects?pid=x&s=resources",
        "environments": "https://home.example.test/projects?pid=x&s=environments",
        "connections": "https://home.example.test/org?s=connections",
    },
}


@dataclass
class AyarHome:
    """SahteHome + şema, ctx-token ve PATCH /v1/config."""

    taban: SahteHome = field(default_factory=SahteHome)
    sema: dict[str, Any] = field(default_factory=lambda: json.loads(json.dumps(SEMA)))
    ctx_durum: int = 200
    ctx_hata: str | None = None
    patch_durum: int = 200
    patch_govde: dict[str, Any] = field(default_factory=lambda: {"changed": ["tp.ci.nightly_hour"],
                                                                 "warnings": []})  # fmt: skip
    kapali: bool = False
    istekler: list[tuple[str, str, dict[str, str], Any]] = field(default_factory=list)
    token_sayac: int = 0

    def __call__(
        self, yontem: str, url: str, basliklar: Mapping[str, str], govde: bytes | None, t: float
    ) -> y.HttpYanit:
        u = urlsplit(url)
        if u.path not in ("/v1/config/schema", "/v1/ctx-token", "/v1/config"):
            return self.taban(yontem, url, basliklar, govde, t)
        if self.kapali:
            raise y.Ulasilamaz("ağ")
        veri = json.loads(govde) if govde else None
        self.istekler.append((yontem, u.path, dict(basliklar), veri))
        if u.path == "/v1/config/schema":
            assert parse_qs(u.query)["project"] == [PID]
            return y.HttpYanit(200, {}, json.dumps(self.sema).encode())
        if u.path == "/v1/ctx-token":
            if self.ctx_durum != 200:
                return y.HttpYanit(self.ctx_durum, {}, json.dumps({"error": self.ctx_hata}).encode())
            self.token_sayac += 1
            return y.HttpYanit(200, {}, json.dumps(
                {"token": f"ctx-{self.token_sayac}", "expires_at": 10_000_300}).encode())
        if "X-Aiprobe-User-Token" not in basliklar:  # Home: ürün SA'sı tek başına yazamaz
            return y.HttpYanit(401, {}, b'{"error":"user_token_required"}')
        return y.HttpYanit(self.patch_durum, {}, json.dumps(self.patch_govde).encode())

    def yollar(self, yol: str) -> list[tuple[str, str, dict[str, str], Any]]:
        return [i for i in self.istekler if i[1] == yol]


BAGLAM = urun_ayari.OturumBaglami(
    sid="s1", uid="kisi-1", session_epoch_ms=1_700_000_000_000, auth_time=1_700_000_000,
    acr="2", ctx_seed="tohum-tohum-tohum-tohum",
)  # fmt: skip


@pytest.fixture
def ayar_home(monkeypatch: pytest.MonkeyPatch) -> Iterator[AyarHome]:
    h = AyarHome()
    saat = [10_000_000.0]
    monkeypatch.setenv("AIPROBE_HOME_RUN_URL", HOME)
    urun_ayari.reset()
    urun_ayari.configure(http=h, id_token=lambda a: f"id:{a}", saat=lambda: saat[0])
    h.saat = saat  # type: ignore[attr-defined]
    yield h
    urun_ayari.reset()


# ------------------------------------------------------------------ istemci (DB'siz)


def test_sema_60_sn_onbellek(ayar_home: AyarHome) -> None:
    urun_ayari.sema(PID)
    urun_ayari.sema(PID)
    assert len(ayar_home.yollar("/v1/config/schema")) == 1
    ayar_home.saat[0] += 61  # type: ignore[attr-defined]
    urun_ayari.sema(PID)
    assert len(ayar_home.yollar("/v1/config/schema")) == 2


def test_kullanici_tokeni_istek_ve_onbellek(ayar_home: AyarHome) -> None:
    assert urun_ayari.kullanici_tokeni(BAGLAM, PID) == "ctx-1"
    _m, _p, bas, govde = ayar_home.yollar("/v1/ctx-token")[0]
    assert govde == {"uid": "kisi-1", "session_epoch_ms": 1_700_000_000_000,
                     "auth_time": 1_700_000_000, "acr": "2",
                     "ctx_seed": "tohum-tohum-tohum-tohum", "project": PID}  # fmt: skip
    assert bas["Authorization"] == f"Bearer id:{HOME}"
    assert urun_ayari.kullanici_tokeni(BAGLAM, PID) == "ctx-1"  # önbellek
    ayar_home.saat[0] += 280  # type: ignore[attr-defined]  # expires_at - 30 sn geçildi
    assert urun_ayari.kullanici_tokeni(BAGLAM, PID) == "ctx-2"
    assert "tohum" not in repr(BAGLAM)


def test_yaz_kullanici_adina_patch(ayar_home: AyarHome) -> None:
    sonuc = urun_ayari.yaz(PID, BAGLAM, {"tp.ci.nightly_hour": 3})
    assert sonuc == {"degisen": ["tp.ci.nightly_hour"], "uyarilar": []}
    (m, _p, bas, govde), = ayar_home.yollar("/v1/config")
    assert m == "PATCH" and bas["X-Aiprobe-User-Token"] == "ctx-1"
    assert govde == {"project": PID, "values": {"tp.ci.nightly_hour": 3}}


@pytest.mark.parametrize("anahtar", ["project.jira.project_key", "tp.jira.site_url",
                                     "common.data.pii_masking", "ap.quota.daily"])  # fmt: skip
def test_ortak_anahtar_yerelde_surface_home_home_a_gitmez(ayar_home: AyarHome, anahtar: str) -> None:
    with pytest.raises(urun_ayari.HomeAyarHatasi) as e:
        urun_ayari.yaz(PID, BAGLAM, {anahtar: "X", "tp.ci.nightly_hour": 2})
    assert (e.value.durum, e.value.kod) == (403, "surface_home") and anahtar in e.value.anahtarlar
    assert ayar_home.yollar("/v1/ctx-token") == [] and ayar_home.yollar("/v1/config") == []


def test_tohumsuz_oturum_yazamaz(ayar_home: AyarHome) -> None:
    with pytest.raises(urun_ayari.HomeAyarHatasi) as e:
        urun_ayari.yaz(PID, None, {"tp.ci.nightly_hour": 2})
    assert (e.value.durum, e.value.kod) == (401, "yeniden_giris")
    assert ayar_home.yollar("/v1/config") == []


@pytest.mark.parametrize(
    ("durum_", "govde", "beklenen", "kod"),
    [
        (403, {"error": "forbidden_key", "keys": ["tp.ci.nightly_hour"]}, 403, "forbidden_key"),
        (403, {"error": "surface_home", "key": "project.x"}, 403, "surface_home"),
        (400, {"error": "invalid_values", "fields": {"tp.ci.nightly_hour": "readonly"}}, 400,
         "invalid_values"),
        (401, {"error": "invalid_ctx_token"}, 401, "invalid_ctx_token"),
        (403, {"error": "user_token_mismatch"}, 403, "user_token_mismatch"),
    ],
)  # fmt: skip
def test_home_hatalari_iletilir(
    ayar_home: AyarHome, durum_: int, govde: dict[str, Any], beklenen: int, kod: str
) -> None:
    ayar_home.patch_durum, ayar_home.patch_govde = durum_, govde
    with pytest.raises(urun_ayari.HomeAyarHatasi) as e:
        urun_ayari.yaz(PID, BAGLAM, {"tp.ci.nightly_hour": 2})
    assert (e.value.durum, e.value.kod) == (beklenen, kod)
    assert e.value.mesaj == urun_ayari.HATA_METINLERI[kod]
    if kod == "invalid_values":
        assert e.value.alanlar == {"tp.ci.nightly_hour": "readonly"}
    if kod == "invalid_ctx_token":  # token önbelleği düşer: sonraki deneme yeni token alır
        ayar_home.patch_durum = 200
        ayar_home.patch_govde = {"changed": [], "warnings": []}
        urun_ayari.yaz(PID, BAGLAM, {"tp.ci.nightly_hour": 2})
        assert ayar_home.token_sayac == 2


def test_ctx_token_reddi_ve_home_yok(ayar_home: AyarHome) -> None:
    ayar_home.ctx_durum, ayar_home.ctx_hata = 401, "invalid_session"
    with pytest.raises(urun_ayari.HomeAyarHatasi) as e:
        urun_ayari.yaz(PID, BAGLAM, {"tp.ci.nightly_hour": 2})
    assert (e.value.durum, e.value.kod) == (401, "invalid_session")
    assert ayar_home.yollar("/v1/config") == []
    urun_ayari.reset()
    urun_ayari.configure(http=ayar_home, id_token=lambda a: "id")
    ayar_home.kapali = True
    with pytest.raises(urun_ayari.HomeAyarHatasi) as e:
        urun_ayari.yaz(PID, BAGLAM, {"tp.ci.nightly_hour": 2})
    assert (e.value.durum, e.value.kod) == (503, "home_unavailable")


# ------------------------------------------------------------------ API (DB)


@pytest.fixture
def home_kipi(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ayar_home: AyarHome, proje: object
) -> Iterator[AyarHome]:
    monkeypatch.setenv("CONFIG_SOURCE", "home")
    monkeypatch.setenv("TP_CONFIG_LKG_PATH", str(tmp_path / "lkg.json"))
    monkeypatch.setenv("TP_SECRET_BROKER", "off")
    yanit = ornek_yanit(
        values={"tp.assistant.model_mode": "off", "tp.ci.nightly_hour": 2,
                "project.jira.project_key": "BAYI", "tp.jira.site_url": "https://x.atlassian.net"},
        secrets={"project.env.db.password": "projects/p/secrets/aiprobe-o1--x/versions/latest"},
        home_links=SEMA["home_links"],
    )  # fmt: skip
    yanit["project"]["pid"] = PID
    ayar_home.taban.yanit = yanit
    durum.reset()
    durum.configure(http=ayar_home, id_token=lambda a: f"id:{a}", temizle=lambda: None,
                    projeler=lambda: [], kaydet=lambda p, k: None,
                    denetim=lambda e, o: None)  # fmt: skip
    yield ayar_home
    durum.reset()


@pytest.fixture
def api(db: object) -> Iterator[TestClient]:
    from tp_core.api.main import create_app
    from tp_core.auth.login import THROTTLE

    THROTTLE._kayit.clear()
    with TestClient(create_app()) as c:
        yield c
    THROTTLE._kayit.clear()


def _giris(c: TestClient, user: Any) -> None:
    c.cookies.clear()
    r = c.post("/auth/login", json={"kullanici_adi": user.kullanici_adi, "parola": PAROLA})
    assert r.status_code == 200, r.text


def test_env_kipinde_salt_okunur(api: TestClient, make_user: Any, proje: object,
                                 monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.delenv("CONFIG_SOURCE", raising=False)
    _giris(api, make_user("admin"))
    r = api.get("/settings")
    assert r.status_code == 200 and r.json()["kaynak"] == "env"
    assert r.json()["duzenlenebilir"] is False
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 409 and r.json()["kod"] == "home_config_yok"


def test_ayarlar_tp_gruplari_ve_ortak_salt_okunur_kart(
    home_kipi: AyarHome, api: TestClient, make_user: Any
) -> None:
    _giris(api, make_user("engineer"))
    r = api.get("/settings")
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["kaynak"] == "home" and v["yetkili"] is True
    # Yerel oturumda Home tohumu yok: düzenleme için yeniden giriş istenir.
    assert v["duzenlenebilir"] is False and v["yeniden_giris_gerekli"] is True
    tp_alanlar = {a["anahtar"]: a for g in v["gruplar"] for a in g["alanlar"]}
    assert set(tp_alanlar) == {"tp.assistant.model_mode", "tp.ci.nightly_hour",
                               "tp.llm.azure_api_key"}  # fmt: skip
    assert all(a["duzenlenebilir"] for a in tp_alanlar.values())
    assert tp_alanlar["tp.ci.nightly_hour"]["deger"] == 2
    assert tp_alanlar["tp.assistant.model_mode"]["secenekler"] == ["live", "off"]
    assert tp_alanlar["tp.llm.azure_api_key"] == {**tp_alanlar["tp.llm.azure_api_key"],
                                                  "sir": True, "sir_tanimli": False}  # fmt: skip
    assert [g["grup"] for g in v["gruplar"]] == ["automation", "assistant"]  # order
    ortak = {k["bolum"]: k for k in v["ortak"]}
    assert list(ortak) == ["resources", "environments", "connections"]
    assert ortak["resources"]["baglanti"] == SEMA["home_links"]["resources"]
    assert ortak["resources"]["etiket"] == "Jira projesi ve kod depoları"
    assert ortak["resources"]["alanlar"][0] == {**ortak["resources"]["alanlar"][0],
                                                "deger": "BAYI", "duzenlenebilir": False}  # fmt: skip
    db_parola = ortak["environments"]["alanlar"][0]
    assert db_parola["sir_tanimli"] is True and "deger" not in db_parola  # sır değeri dönmez
    assert "aiprobe-o1" not in r.text
    assert "tp.jira.mentions.admin" not in r.text  # gizli anahtar (K-10)
    assert isinstance(v["bekleyen"], list)


def test_yeniden_baslatma_bekleyen_bandi(home_kipi: AyarHome, api: TestClient, make_user: Any,
                                         monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    monkeypatch.setitem(durum._DURUM.__dict__, "bekleyen", ["JIRA_PROJECT", "JIRA_READ_TOKEN"])
    _giris(api, make_user("viewer"))
    v = api.get("/settings").json()
    assert v["bekleyen"] == ["JIRA_PROJECT", "JIRA_READ_TOKEN"]
    assert v["yetkili"] is False and v["duzenlenebilir"] is False


def test_ortak_anahtar_yazimi_403_surface_home(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.ayarlar import api as ayarlar_api

    monkeypatch.setattr(ayarlar_api, "_oturum_baglami", lambda o: BAGLAM)
    _giris(api, make_user("admin"))
    r = api.put("/settings", json={"values": {"project.jira.project_key": "KOTU"}})
    assert r.status_code == 403 and r.json()["kod"] == "surface_home"
    assert r.json()["anahtarlar"] == ["project.jira.project_key"]
    assert "AI Probe'da" in r.json()["detail"]
    assert home_kipi.yollar("/v1/config") == [] and home_kipi.yollar("/v1/ctx-token") == []


def test_yetkisiz_rol_yazamaz(home_kipi: AyarHome, api: TestClient, make_user: Any) -> None:
    _giris(api, make_user("tester"))
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 403 and r.json()["kod"] == "yetki_yok"
    assert home_kipi.yollar("/v1/config") == []


def test_tohumsuz_oturum_401_yeniden_giris(home_kipi: AyarHome, api: TestClient,
                                           make_user: Any) -> None:  # fmt: skip
    _giris(api, make_user("analyst"))
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 401 and r.json()["kod"] == "yeniden_giris"
    assert home_kipi.yollar("/v1/config") == []


def test_kullanici_adina_yazma_ve_denetim(
    home_kipi: AyarHome, api: TestClient, make_user: Any, engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    from tp_core.features.ayarlar import api as ayarlar_api

    monkeypatch.setattr(ayarlar_api, "_oturum_baglami", lambda o: BAGLAM)
    u = make_user("engineer")
    _giris(api, u)
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 200, r.text
    assert r.json()["degisen"] == ["tp.ci.nightly_hour"] and "ayarlar" in r.json()
    (_m, _p, bas, govde), = home_kipi.yollar("/v1/config")
    assert bas["X-Aiprobe-User-Token"] == "ctx-1" and govde["values"] == {"tp.ci.nightly_hour": 3}
    with engine.connect() as c:
        ozet = c.execute(text("SELECT ozet FROM audit_event WHERE eylem = 'settings.home_write' "
                              "AND aktor = :a"), {"a": u.kullanici_adi}).scalar_one()  # fmt: skip
    assert ozet["anahtarlar"] == ["tp.ci.nightly_hour"] and "3" not in json.dumps(ozet["anahtarlar"])


def test_home_invalid_values_alanlarla_iletilir(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.ayarlar import api as ayarlar_api

    monkeypatch.setattr(ayarlar_api, "_oturum_baglami", lambda o: BAGLAM)
    home_kipi.patch_durum = 400
    home_kipi.patch_govde = {"error": "invalid_values", "message": "x",
                             "fields": {"tp.ci.nightly_hour": "readonly"}}  # fmt: skip
    _giris(api, make_user("admin"))
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 400 and r.json()["kod"] == "invalid_values"
    assert r.json()["alanlar"] == {"tp.ci.nightly_hour": "readonly"}
    assert r.json()["alan_aciklamalari"] == {"tp.ci.nightly_hour": "Salt okunur"}
    home_kipi.patch_durum = 403
    home_kipi.patch_govde = {"error": "forbidden_key", "keys": ["tp.ci.nightly_hour"]}
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 403 and r.json()["kod"] == "forbidden_key"
    assert "yetkiniz yok" in r.json()["detail"]
    home_kipi.kapali = True
    r = api.put("/settings", json={"values": {"tp.ci.nightly_hour": 3}})
    assert r.status_code == 503 and r.json()["kod"] == "home_unavailable"


def test_alan_coklu_secim_ve_etiketler() -> None:
    """Tek düzenleme yeri (koordinatör, 2026-12-11): `surface: product` T anahtarları TP'de
    düzenlenir; `items_enum` listeleri onay kutusu olarak çizilsin diye seçenekler ve
    `enum_labels` Türkçe etiketleri portala geçer."""
    from tp_core.features.ayarlar.api import _alan

    k = {
        "full_key": "tp.ci.sauce_triggers",
        "type": "list",
        "label": {"tr": "Cihaz bulutu tetikleri"},
        "items_enum": ["pr", "push", "deploy"],
        "enum_labels": {"pr": {"tr": "Çekme isteği (PR)", "en": "Pull request"}, "push": "Push"},
        "default": ["push"],
    }
    a = _alan(k, {}, {}, duzenlenebilir=True)
    assert a["coklu_secenekler"] == ["pr", "push", "deploy"]
    assert a["secenek_etiketleri"] == {"pr": "Çekme isteği (PR)", "push": "Push"}
    assert a["deger"] == ["push"] and a["duzenlenebilir"] is True
    tek_k = {**k, "type": "enum", "enum": ["a"], "items_enum": None}
    tek = _alan(tek_k, {}, {}, duzenlenebilir=True)
    assert "coklu_secenekler" not in tek and tek["secenekler"] == ["a"]


# ------------------------------------------------- ürün sahibi ilkesi: tek düzenleme yeri TP

# Home 4a584a5 (2026-12-11): `surface: product` T sınıfı, Home'un artık YAZMADIĞI tp.* anahtarları
# (Home proje sayfasında salt okunur + "Testing Probe'da düzenle ↗" → TP /ayarlar). Kaynak: Home
# `settings/registry/tp.yaml` + `KeyDef.product_writes`. Biri TP'de düzenlenemezse ayar hiçbir
# yerden düzenlenemez: liste Home ile birlikte güncellenmeli.
# Sütunlar: anahtar, tür, örnek değer, seçenekler.
URUN_SAHIBI: tuple[tuple[str, str, Any, list[str] | None], ...] = (
    ("tp.jira.mention_analyst", "string", "712020:analist", None),
    ("tp.jira.mention_po", "string", "712020:po", None),
    ("tp.jira.mention_engineer", "string", "712020:muh", None),
    ("tp.jira.mention_tester", "string", "712020:test", None),
    ("tp.test_management.type", "enum", "xray", ["jira", "xray"]),
    ("tp.jira.trigger_enabled", "bool", True, None),
    ("tp.jira.trigger_status", "string", "QA To Do", None),
    ("tp.jira.trigger_interval_s", "int", 120, None),
    ("tp.jira.trigger_auto_case", "bool", False, None),
    ("tp.repo.evidence_name", "string", "kanit", None),
    ("tp.repo.e2e_root", "string", "e2e", None),
    ("tp.repo.e2e_java_root", "string", "e2e-java", None),
    ("tp.repo.e2e_app_root", "string", "e2e-app", None),
    ("tp.repo.e2e_python_root", "string", "e2e-python", None),
    ("tp.repo.e2e_csharp_root", "string", "e2e-csharp", None),
    ("tp.repo.e2e_app_python_root", "string", "e2e-app-python", None),
    ("tp.repo.e2e_app_csharp_root", "string", "e2e-app-csharp", None),
    ("tp.repo.android_kotlin_root", "string", "android-kotlin", None),
    ("tp.repo.ios_swift_root", "string", "ios-swift", None),
    ("tp.repo.app_paths", "list", ["src/"], None),
    ("tp.repos.android.test_root", "string", "android", None),
    ("tp.repos.android.test_root_python", "string", "android-py", None),
    ("tp.repos.android.test_root_kotlin", "string", "android-kt", None),
    ("tp.repos.android.app_paths", "list", ["app/"], None),
    ("tp.repos.android.required_checks", "list", ["build"], None),
    ("tp.repos.ios.test_root", "string", "ios", None),
    ("tp.repos.ios.test_root_python", "string", "ios-py", None),
    ("tp.repos.ios.test_root_swift", "string", "ios-swift", None),
    ("tp.repos.ios.app_paths", "list", ["ios/"], None),
    ("tp.repos.ios.required_checks", "list", ["build"], None),
    ("tp.repos.windows.test_root", "string", "windows", None),
    ("tp.repos.windows.test_root_python", "string", "windows-py", None),
    ("tp.repos.windows.test_root_csharp", "string", "windows-cs", None),
    ("tp.repos.windows.app_paths", "list", ["win/"], None),
    ("tp.repos.windows.required_checks", "list", ["build"], None),
    ("tp.ci.required_checks", "list", ["ci"], None),
    ("tp.web.languages", "list", ["ts", "java"], ["ts", "java", "python", "csharp"]),
    ("tp.android.languages", "list", ["kotlin"], ["java", "python", "kotlin"]),
    ("tp.ios.languages", "list", ["swift"], ["java", "python", "swift"]),
    ("tp.windows.languages", "list", ["csharp"], ["java", "python", "csharp"]),
    ("tp.ci.nightly_time", "enum", "02:00", ["kapali", "02:00"]),
    ("tp.ci.sauce_triggers", "list", ["push"], ["pr", "push", "deploy", "nightly", "manual"]),
    ("tp.demo.reset_enabled", "bool", True, None),
)


def _urun_sahibi_sema() -> dict[str, Any]:
    keys: list[dict[str, Any]] = []
    for tam, tur, _ornek, secenek in URUN_SAHIBI:
        k: dict[str, Any] = {"full_key": tam, "type": tur, "class": "T", "surface": "product",
                             "group": tam.split(".")[1], "label": {"tr": tam},
                             "editable_in_product": True}  # fmt: skip
        if secenek and tur == "enum":
            k["enum"] = secenek
        elif secenek:
            k["items_enum"] = secenek
        keys.append(k)
    return {**SEMA, "keys": [*SEMA["keys"], *keys]}


def test_urun_sahibi_listesi_43_tp_anahtari() -> None:
    assert len({a for a, *_ in URUN_SAHIBI}) == len(URUN_SAHIBI) == 43


def test_urun_sahibi_anahtarlarin_hepsi_yerelde_yazilabilir(ayar_home: AyarHome) -> None:
    """Her anahtar Home'a gider (yerel süzgeç reddetmez) ve kullanıcı adına PATCH'lenir."""
    ayar_home.sema = _urun_sahibi_sema()
    s = urun_ayari.sema(PID)
    assert {a for a, *_ in URUN_SAHIBI} <= set(urun_ayari.duzenlenebilir_anahtarlar(s))
    degerler = {a: ornek for a, _t, ornek, _s in URUN_SAHIBI}
    urun_ayari.yaz(PID, BAGLAM, degerler)
    ((_m, _p, _b, govde),) = ayar_home.yollar("/v1/config")
    assert govde == {"project": PID, "values": degerler}


def test_urun_sahibi_anahtarlari_ayarlar_ekraninda_duzenlenebilir(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.features.ayarlar import api as ayarlar_api

    monkeypatch.setattr(ayarlar_api, "_oturum_baglami", lambda o: BAGLAM)
    home_kipi.sema = _urun_sahibi_sema()
    from tp_core.features.otomasyon.ayarlar import HOME_ANAHTARLARI

    _giris(api, make_user("engineer"))
    v = api.get("/settings").json()
    alanlar = {a["anahtar"]: a for g in v["gruplar"] for a in g["alanlar"]}
    for tam, tur, _ornek, secenek in URUN_SAHIBI:
        assert tam in alanlar, tam
        # B26: Jira tetiği anahtarları Otomasyon ekranında düzenlenir (yine TP'de düzenlenebilir).
        beklenen = tam not in HOME_ANAHTARLARI
        assert alanlar[tam]["duzenlenebilir"] is beklenen, tam
        assert alanlar[tam]["tur"] == tur, tam
        if not beklenen:
            assert alanlar[tam]["yonetim_yolu"] == "/otomasyon", tam
        if secenek and tur == "list":
            assert alanlar[tam]["coklu_secenekler"] == secenek, tam
    assert not any(k["alanlar"] and k["bolum"] == "tp" for k in v["ortak"])
    home_kipi.patch_govde = {"changed": [a for a, *_ in URUN_SAHIBI], "warnings": []}
    degerler = {a: ornek for a, _t, ornek, _s in URUN_SAHIBI if a not in HOME_ANAHTARLARI}
    r = api.put("/settings", json={"values": degerler})
    assert r.status_code == 200, r.text
    ((_m, _p, _b, govde),) = home_kipi.yollar("/v1/config")
    assert govde["values"] == degerler


def test_po_onaycilari_gorunen_adla_doner(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Canlı duman 3 K-10: kişi alanı (Home `person_multi`) ham accountId yerine Jira görünen
    adıyla döner; çözülemeyen kimlik `ad: None` (ekranda "Bilinmeyen Jira kullanıcısı")."""
    from tp_core.features.ayarlar import api as ayar_api

    home_kipi.sema["keys"].append(
        {"full_key": "project.jira.po_account_ids", "type": "list", "group": "project_jira",
         "label": {"tr": "PO onaycıları"}, "editable_in_product": False,
         "home_section": "resources",
         "ui": {"control": "person_multi", "options": {"source": "jira_users"}}}
    )  # fmt: skip
    yanit = home_kipi.taban.yanit
    yanit["values"]["project.jira.po_account_ids"] = ["712020:aaa", "712020:bbb", "712020:aaa"]
    cagrilar: list[str] = []

    def fabrika(pid: str) -> Any:
        assert pid == PID

        def coz(i: str) -> str | None:
            cagrilar.append(i)
            return {"712020:aaa": "Ayşe Yılmaz"}.get(i)

        return coz

    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", fabrika)
    ayar_api.kisi_onbellegini_temizle()
    yanit["etag"] = "v2"
    durum.yenile()
    _giris(api, make_user("engineer"))
    r = api.get("/settings")
    assert r.status_code == 200, r.text
    ortak = {k["bolum"]: k for k in r.json()["ortak"]}
    po = next(
        a for a in ortak["resources"]["alanlar"] if a["anahtar"] == "project.jira.po_account_ids"
    )
    assert po["duzenlenebilir"] is False
    assert po["kisiler"] == [{"id": "712020:aaa", "ad": "Ayşe Yılmaz"},
                             {"id": "712020:bbb", "ad": None}]  # fmt: skip
    # İkinci okuma önbellekten: Jira'ya yeniden gidilmez.
    assert api.get("/settings").status_code == 200
    assert cagrilar == ["712020:aaa", "712020:bbb"]
    ayar_api.kisi_onbellegini_temizle()


def test_kisi_adlari_jira_hatasinda_kalanlari_denemez(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.features.ayarlar import api as ayar_api

    cagrilar: list[str] = []

    def coz(i: str) -> str | None:
        cagrilar.append(i)
        raise RuntimeError("Jira kapalı")

    monkeypatch.setattr(ayar_api, "kayitli_ad_okuyucu", lambda pid, ids, s: {})
    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", lambda pid: coz)
    ayar_api.kisi_onbellegini_temizle()
    assert ayar_api.kisi_adlari("p", ["a", "b", "c"]) == {"a": None, "b": None, "c": None}
    assert cagrilar == ["a"]

    def bozuk(pid: str) -> Any:
        raise RuntimeError("istemci kurulamadı")

    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", bozuk)
    assert ayar_api.kisi_adlari("q", ["x"]) == {"x": None}
    ayar_api.kisi_onbellegini_temizle()


def test_gereksinim_po_onaylayani_jira_adiyla(monkeypatch: pytest.MonkeyPatch) -> None:
    """Canlı duman 4 T-3: Jira etiketli PO onayında ayrıntı ekranı accountId yerine adı alır."""
    from tp_core.features.ayarlar import api as ayar_api
    from tp_core.features.requirements.serialize import po_onaylayan_adi

    monkeypatch.setattr(ayar_api, "kayitli_ad_okuyucu", lambda pid, ids, s: {})
    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", lambda pid: {"712020:abc": "Ayşe PO"}.get)
    ayar_api.kisi_onbellegini_temizle()
    assert po_onaylayan_adi("p", "712020:abc") == "Ayşe PO"
    assert po_onaylayan_adi("p", "bilinmeyen") is None

    def bozuk(pid: str) -> Any:
        raise RuntimeError("Jira kapalı")

    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", bozuk)
    ayar_api.kisi_onbellegini_temizle()
    assert po_onaylayan_adi(None, "712020:xyz") is None
    ayar_api.kisi_onbellegini_temizle()


def test_kisi_adlari_once_kayitli_tablodan_sonra_canli(monkeypatch: pytest.MonkeyPatch) -> None:
    """Canlı duman 4 T-2/T-3: OAuth kipinde core-api Jira'ya çıkamaz (canlı çözücü kurulamaz);
    worker'ın yazdığı ad tablodan gelir. Tablo her istekte okunur: canlı çözücünün 5 dk'lık
    "bulunamadı" hatırası worker'ın sonradan yazdığı adı gizlemez."""
    from tp_core.features.ayarlar import api as ayar_api

    tablo: dict[str, str] = {}
    monkeypatch.setattr(ayar_api, "kayitli_ad_okuyucu", lambda pid, ids, s: dict(tablo))

    def oauth_api_sureci(pid: str) -> Any:
        raise RuntimeError("bağlantı token'ı yalnız core-worker'da")

    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", oauth_api_sureci)
    ayar_api.kisi_onbellegini_temizle()
    assert ayar_api.kisi_adlari("p", ["712020:a"]) == {"712020:a": None}
    tablo["712020:a"] = "Ayşe PO"  # worker PO turunda yazdı
    assert ayar_api.kisi_adlari("p", ["712020:a"]) == {"712020:a": "Ayşe PO"}

    def okunamaz(pid: str, ids: list[str], s: Any) -> dict[str, str]:
        raise RuntimeError("db yok")

    monkeypatch.setattr(ayar_api, "kayitli_ad_okuyucu", okunamaz)
    assert ayar_api.kisi_adlari("p", ["712020:a"]) == {"712020:a": "Ayşe PO"}  # bellek önbelleği
    assert ayar_api.kisi_adlari("p", ["712020:b"]) == {"712020:b": None}
    ayar_api.kisi_onbellegini_temizle()


def test_jira_kisi_adi_worker_tazeler_api_okur(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
) -> None:
    """Worker (`jira_kisi.tazele`) yapılandırılmış PO onaycılarını ve Jira etiketiyle onaylayanı
    çözer; Ayarlar (core-api, Jira'ya çıkamıyor) adı tablodan gösterir. Bulunamayan hesap silinir,
    Jira hatasında tur kesilir, taze ad yeniden sorulmaz."""
    from tp_core.features.ayarlar import api as ayar_api
    from tp_core.features.ayarlar import jira_kisi
    from tp_core.models import session_scope

    ekle = text(
        "INSERT INTO requirement (id, project_id, kaynak, baslik, kaynak_hash, po_onaylayan) "
        "VALUES (gen_random_uuid(), :pid, 'free_text', 'b', 'h', :k)"
    )
    with engine.begin() as c:
        c.execute(ekle, {"pid": PID, "k": "712020:cccc3333"})
        c.execute(ekle, {"pid": PID, "k": "po@firma.com"})
        c.execute(ekle, {"pid": "baska", "k": "712020:dddd4444"})

    class SahteJira:
        def __init__(self, adlar: dict[str, str | None], bozuk: str | None = None) -> None:
            self.adlar, self.bozuk, self.sorulan = adlar, bozuk, []  # type: ignore[var-annotated]

        def kullanici_adi(self, k: str) -> str | None:
            self.sorulan.append(k)
            if k == self.bozuk:
                raise RuntimeError("Jira kapalı")
            return self.adlar.get(k)

    j = SahteJira({"712020:aaaa1111": "Ayşe Yılmaz", "712020:cccc3333": "Cem PO"})
    yapilandirilan = ["712020:aaaa1111", " 712020:bbbb2222", ""]
    sonuc = jira_kisi.tazele(session_scope, PID, lambda: j, yapilandirilan)
    # Başka projenin onaylayanı ve e-posta kimliği sorulmaz.
    assert j.sorulan == ["712020:aaaa1111", "712020:bbbb2222", "712020:cccc3333"]
    assert sonuc == {"cozulen": 2, "bulunamayan": 1, "hata": 0}
    # Taze adlar yeniden sorulmaz; bulunamayan yeniden denenir.
    j2 = SahteJira({}, bozuk="712020:bbbb2222")
    sonuc = jira_kisi.tazele(session_scope, PID, lambda: j2, yapilandirilan)
    assert sonuc == {"cozulen": 0, "bulunamayan": 0, "hata": 1}
    assert j2.sorulan == ["712020:bbbb2222"]

    home_kipi.sema["keys"].append(
        {"full_key": "project.jira.po_account_ids", "type": "list", "group": "project_jira",
         "label": {"tr": "PO onaycıları"}, "editable_in_product": False,
         "home_section": "resources",
         "ui": {"control": "person_multi", "options": {"source": "jira_users"}}}
    )  # fmt: skip
    degerler = home_kipi.taban.yanit["values"]
    degerler["project.jira.po_account_ids"] = ["712020:aaaa1111", "712020:bbbb2222"]

    def oauth_api_sureci(pid: str) -> Any:
        raise RuntimeError("bağlantı token'ı yalnız core-worker'da")

    monkeypatch.setattr(ayar_api, "ad_cozucu_fabrikasi", oauth_api_sureci)
    ayar_api.kisi_onbellegini_temizle()
    home_kipi.taban.yanit["etag"] = "v2"
    durum.yenile()
    _giris(api, make_user("engineer"))
    r = api.get("/settings")
    assert r.status_code == 200, r.text
    ortak = {k["bolum"]: k for k in r.json()["ortak"]}
    po = next(
        a for a in ortak["resources"]["alanlar"] if a["anahtar"] == "project.jira.po_account_ids"
    )
    assert po["kisiler"] == [{"id": "712020:aaaa1111", "ad": "Ayşe Yılmaz"},
                             {"id": "712020:bbbb2222", "ad": None}]  # fmt: skip
    ayar_api.kisi_onbellegini_temizle()


def test_jira_hesap_kimligi_bicimi() -> None:
    from tp_core.features.requirements.serialize import JIRA_HESAP_KIMLIGI

    assert JIRA_HESAP_KIMLIGI.match("712020:276f9f7c-a7bd-441a-8cdc-ffbea7b1cf21")
    assert JIRA_HESAP_KIMLIGI.match("5b10a2844c20165700ede21g") is None  # 'g' onaltılık değil
    assert JIRA_HESAP_KIMLIGI.match("5b10a2844c20165700ede21f")
    assert JIRA_HESAP_KIMLIGI.match("po@sim.local") is None


# ------------------------------------------------- B26: otomasyon ayarlarında tek doğruluk kaynağı

OTOMASYON_HOME_ANAHTARLARI: tuple[tuple[str, str, Any], ...] = (
    ("tp.automation.auto_codegen", "bool", True),
    ("tp.jira.trigger_enabled", "bool", True),
    ("tp.jira.trigger_status", "string", "QA To Do"),
    ("tp.jira.trigger_interval_s", "int", 60),
    ("tp.jira.trigger_auto_case", "bool", True),
)


def _otomasyon_semasi(home_kipi: AyarHome) -> None:
    """Canlıdaki gibi: Home kaydında otomasyon anahtarları açık/60 sn (Home değeri)."""
    for tam, tur, deger in OTOMASYON_HOME_ANAHTARLARI:
        home_kipi.sema["keys"].append(
            {"full_key": tam, "type": tur, "group": "automation", "label": {"tr": tam},
             "editable_in_product": True, "default": deger}
        )  # fmt: skip
        home_kipi.taban.yanit["values"][tam] = deger
    home_kipi.taban.yanit["etag"] = "v-otomasyon"
    durum.yenile()


def test_b26_settings_otomasyon_alanlari_etkili_degeri_gosterir(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B26: Ayarlar ekranı Home değerini (açık, 60 sn) değil `/automation-settings`in etkili
    değerini (kapalı, 30 sn) gösterir; alanlar salt okunur ve Otomasyon ekranına yönlendirir."""
    from tp_core.features.otomasyon import ayarlar as oto

    monkeypatch.setattr(oto, "jira_sim_mi", lambda: False)
    _otomasyon_semasi(home_kipi)
    _giris(api, make_user("engineer"))
    r = api.put("/automation-settings/otomatik_kod_uretimi", json={"acik": False})
    assert r.status_code == 200, r.text
    r = api.put("/automation-settings/jira_tetik",
                json={"acik": False, "aralik_s": 30, "otomatik_case": False})  # fmt: skip
    assert r.status_code == 200, r.text
    gercek = api.get("/automation-settings").json()
    v = api.get("/settings").json()
    alanlar = {a["anahtar"]: a for g in v["gruplar"] for a in g["alanlar"]}
    assert alanlar["tp.automation.auto_codegen"]["deger"] is gercek["otomatik_kod_uretimi"]["acik"]
    assert alanlar["tp.automation.auto_codegen"]["deger"] is False
    assert alanlar["tp.jira.trigger_enabled"]["deger"] is False
    assert alanlar["tp.jira.trigger_interval_s"]["deger"] == gercek["jira_tetik"]["aralik_s"] == 30
    assert alanlar["tp.jira.trigger_auto_case"]["deger"] is False
    assert alanlar["tp.jira.trigger_status"]["deger"] == "QA To Do"
    for tam, *_ in OTOMASYON_HOME_ANAHTARLARI:
        assert alanlar[tam]["duzenlenebilir"] is False, tam
        assert alanlar[tam]["kaynak"] == "otomasyon", tam
        assert alanlar[tam]["yonetim_yolu"] == "/otomasyon", tam
    # Diğer tp.* alanları Home'dan gelmeye devam eder.
    assert alanlar["tp.ci.nightly_hour"]["duzenlenebilir"] is True


def test_b26_satir_yokken_urun_varsayilani_gosterilir(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Satır yoksa etkili değer TP varsayılanıdır (gerçek Jira'da tetik kapalı, K14), Home değil."""
    from tp_core.features.otomasyon import ayarlar as oto

    monkeypatch.setattr(oto, "jira_sim_mi", lambda: False)
    _otomasyon_semasi(home_kipi)
    _giris(api, make_user("viewer"))
    alanlar = {a["anahtar"]: a for g in api.get("/settings").json()["gruplar"]
               for a in g["alanlar"]}  # fmt: skip
    assert alanlar["tp.jira.trigger_enabled"]["deger"] is False  # Home: True


def test_b26_put_settings_otomasyon_anahtarini_reddeder(
    home_kipi: AyarHome, api: TestClient, make_user: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B26: Ayarlar'dan kaydetme Home'a etkisiz değer yazmaz; 409 + Otomasyon ekranı."""
    from tp_core.features.ayarlar import api as ayarlar_api

    monkeypatch.setattr(ayarlar_api, "_oturum_baglami", lambda o: BAGLAM)
    _otomasyon_semasi(home_kipi)
    _giris(api, make_user("engineer"))
    r = api.put("/settings", json={"values": {"tp.jira.trigger_enabled": True,
                                              "tp.ci.nightly_hour": 3}})  # fmt: skip
    assert r.status_code == 409, r.text
    assert r.json()["kod"] == "otomasyon_ekrani"
    assert r.json()["anahtarlar"] == ["tp.jira.trigger_enabled"]
    assert r.json()["yonetim_yolu"] == "/otomasyon"
    assert home_kipi.yollar("/v1/config") == []
