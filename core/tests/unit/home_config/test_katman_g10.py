"""AP-ÜRÜNLEŞTİRME G10 / L1 / L4 / L5 — Home'suz yol, LKG 24 saat, bakım kipi, installs okuyucu.

- G10: `TP_ORTAM=prod` iken `CONFIG_SOURCE=env` reddedilir (açılış CLI'si çıkış 4, çekirdek
  `baslangic_denetimi` RuntimeError); açık istisna `TP_CONFIG_ENV_ISTISNA=ci|replay|eval`.
- L1: LKG 24 saatten eskiyse "AI Probe bekleniyor" bakım kipi (giriş/yazma 503
  `home_unavailable_maintenance`; okuma ve sağlık açık); çalışma anında da aynı; Home dönünce kalkar.
- L4: `installs` env görünümünde değil; proje bazında `home_config.installs` ile, çalışma anında.
- L5: AP kurulu değilken (installs.ap yok) TP akışları kırılmaz: `off`, özellikler/env görünümü aynı.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.unit.home_config.sahte_home import HOME, SM_PROJESI, SahteHome, ornek_yanit
from tp_core.api.bakim import KOD, BakimKipi, engellenir_mi
from tp_core.home_config import __main__ as cli
from tp_core.home_config import durum, installs
from tp_core.home_config import yukleyici as y

GUN = 24 * 3600

# ------------------------------------------------------------------ G10


@pytest.mark.parametrize(
    ("env", "red"),
    [
        ({}, False),
        ({"TP_ORTAM": "dev"}, False),
        ({"TP_ORTAM": "staging"}, False),
        ({"TP_ORTAM": "prod"}, True),
        ({"TP_ORTAM": "prod", "CONFIG_SOURCE": "env"}, True),
        ({"TP_ORTAM": "prod", "CONFIG_SOURCE": "home"}, False),
        ({"TP_ORTAM": "prod", "TP_CONFIG_ENV_ISTISNA": "ci"}, False),
        ({"TP_ORTAM": "prod", "TP_CONFIG_ENV_ISTISNA": "REPLAY"}, False),
        ({"TP_ORTAM": "prod", "TP_CONFIG_ENV_ISTISNA": "eval"}, False),
        ({"TP_ORTAM": "prod", "TP_CONFIG_ENV_ISTISNA": "demo"}, True),
        ({"DEPLOYMENT_TIER": "prod"}, True),
        ({"TP_ORTAM": "dev", "DEPLOYMENT_TIER": "prod"}, False),  # TP_ORTAM önceliklidir
    ],
)
def test_env_kipi_reddi(env: dict[str, str], red: bool) -> None:
    assert (y.env_kipi_reddi(env) is not None) is red


def test_cli_prod_env_kipi_acilisi_reddeder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / ".env"
    env.write_text("CONFIG_SOURCE=env\nTP_ORTAM=prod\n")
    home = SahteHome()
    assert cli.calistir(str(env), None, http=home) == cli.CIKIS_ENV_YASAK == 4
    assert home.istekler == [] and "üretimde" in capsys.readouterr().err
    env.write_text("CONFIG_SOURCE=env\nTP_ORTAM=prod\nTP_CONFIG_ENV_ISTISNA=replay\n")
    assert cli.calistir(str(env), None, http=home) == 0


def test_cekirdek_baslangic_denetimi_prod_env_kipi(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.config import baslangic_denetimi, get_settings

    monkeypatch.setenv("TP_ORTAM", "prod")
    monkeypatch.delenv("TP_CONFIG_ENV_ISTISNA", raising=False)
    monkeypatch.delenv("CONFIG_SOURCE", raising=False)
    monkeypatch.setenv("TP_DEMO_MODE", "0")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="CONFIG_SOURCE=env"):
            baslangic_denetimi()
        monkeypatch.setenv("TP_CONFIG_ENV_ISTISNA", "eval")
        baslangic_denetimi()
        monkeypatch.delenv("TP_CONFIG_ENV_ISTISNA")
        monkeypatch.setenv("TP_ORTAM", "dev")
        get_settings.cache_clear()
        baslangic_denetimi()  # varsayılan davranış değişmez
    finally:
        get_settings.cache_clear()


# ------------------------------------------------------------------ L1: LKG yaşı (yükleyici)


def _istemci(home: SahteHome) -> y.HomeConfigIstemcisi:
    return y.HomeConfigIstemcisi(HOME, "aaaabbbbcccc", lambda a: f"id:{a}", http=home)


def _lkg_yaslandir(yol: Path, saniye: float) -> None:
    v = json.loads(yol.read_text())
    v["alindi"] = int(time.time() - saniye)
    yol.write_text(json.dumps(v))


def test_yukleyici_lkg_yasi_ve_304_tazeleme(tmp_path: Path) -> None:
    lkg = tmp_path / "lkg.json"
    saat = [1_000_000.0]
    yk = y.Yukleyici(_istemci(SahteHome()), str(lkg), saat=lambda: saat[0])
    s = yk.yukle()
    assert s.kaynak == "home" and s.dogrulandi == saat[0] and s.lkg_yasi() is None
    assert json.loads(lkg.read_text())["alindi"] == int(saat[0])
    # 304: doğrulama zamanı ilerler; LKG dosyası en çok saatte bir tazelenir.
    saat[0] += 120
    assert yk.yukle().dogrulandi == saat[0]
    assert json.loads(lkg.read_text())["alindi"] == 1_000_000
    saat[0] += 3600
    yk.yukle()
    assert json.loads(lkg.read_text())["alindi"] == int(saat[0])
    # Yeni süreç, Home kapalı: LKG'nin `alindi`'si yaş olur.
    s2 = y.Yukleyici(_istemci(SahteHome(kapali=True)), str(lkg)).yukle()
    assert s2.kaynak == "lkg" and s2.dogrulandi == int(saat[0])
    assert s2.lkg_yasi(simdi=saat[0] + 10) == pytest.approx(10, abs=1)


def _home_env(tmp_path: Path) -> Path:
    env = tmp_path / ".env"
    env.write_text(
        "CONFIG_SOURCE=home\nTP_HOME_PROJECT=aaaabbbbcccc\n"
        f"AIPROBE_HOME_RUN_URL={HOME}\nSECRETS_PROJECT={SM_PROJESI}\nTP_SECRET_BROKER=off\n"
    )
    return env


def test_cli_lkg_24_saatten_eski_bakim_isareti(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lkg = tmp_path / "lkg.json"
    home = SahteHome()
    assert cli.calistir(str(_home_env(tmp_path)), str(lkg), http=home,
                        kimlik=y.MetadataKimligi(home)) == 0  # fmt: skip
    # Home kapalı, LKG 23 saatlik: normal açılış (işaret yok).
    _lkg_yaslandir(lkg, 23 * 3600)
    env = _home_env(tmp_path)
    kapali = SahteHome(kapali=True)
    assert cli.calistir(str(env), str(lkg), http=kapali, kimlik=y.MetadataKimligi(kapali)) == 0
    assert y.BAKIM_ENV not in y.env_metni_coz(env.read_text())
    # LKG 25 saatlik: açılış sürer ama bakım işareti yazılır (okuma açık).
    _lkg_yaslandir(lkg, 25 * 3600)
    env = _home_env(tmp_path)
    assert cli.calistir(str(env), str(lkg), http=kapali, kimlik=y.MetadataKimligi(kapali)) == 0
    sonuc = y.env_metni_coz(env.read_text())
    assert sonuc[y.BAKIM_ENV] == y.BAKIM_HOME_BEKLENIYOR
    assert sonuc["JIRA_PROJECT"] == "TPD"  # LKG değerleriyle okuma açık
    assert "bakım kipi" in capsys.readouterr().err
    # Home döndü: aynı dosya yeniden üretilince işaret düşer.
    assert cli.calistir(str(env), str(lkg), http=home, kimlik=y.MetadataKimligi(home)) == 0
    assert y.BAKIM_ENV not in y.env_metni_coz(env.read_text())


# ------------------------------------------------------------------ L1: çalışan süreç + ara katman


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SahteHome]:
    sahte = SahteHome()
    for k in [*durum.CALISMA_ANINDA, y.BAKIM_ENV, y.LKG_UST_SINIR_ENV]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CONFIG_SOURCE", "home")
    monkeypatch.setenv("TP_HOME_PROJECT", "aaaabbbbcccc")
    monkeypatch.setenv("AIPROBE_HOME_RUN_URL", HOME)
    monkeypatch.setenv("TP_CONFIG_LKG_PATH", str(tmp_path / "lkg.json"))
    durum.reset()
    durum.configure(http=sahte, id_token=lambda a: f"id:{a}", temizle=lambda: None,
                    projeler=lambda: [])  # fmt: skip
    yield sahte
    durum.reset()


def test_calisma_aninda_home_24_saatten_uzun_yok_bakim(home: SahteHome) -> None:
    durum.yenile("core-api")
    assert durum.bakim_nedeni() is None
    home.kapali = True
    durum.yenile("core-api")
    assert durum.ozet()["kaynak"] == "lkg"
    assert durum.bakim_nedeni() is None  # yeni kesinti: LKG taze
    assert durum.bakim_nedeni(simdi=time.time() + GUN + 60) == "lkg_suresi_doldu"
    home.kapali = False
    durum.yenile("core-api")
    assert durum.bakim_nedeni(simdi=time.time() + GUN + 60) is None  # Home döndü


def test_acilista_eski_lkg_bakim_ve_home_donunce_kalkar(
    home: SahteHome, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    durum.yenile("core-api")
    _lkg_yaslandir(tmp_path / "lkg.json", 25 * 3600)
    durum.reset()
    durum.configure(http=home, id_token=lambda a: f"id:{a}", temizle=lambda: None,
                    projeler=lambda: [])  # fmt: skip
    home.kapali = True
    monkeypatch.setenv(y.BAKIM_ENV, y.BAKIM_HOME_BEKLENIYOR)
    durum.yenile("core-api")
    assert durum.bakim_nedeni() == "lkg_suresi_doldu"
    assert durum.etkin() is not None  # okuma için LKG config'i duruyor
    home.kapali = False
    durum.yenile("core-api")
    assert durum.bakim_nedeni() is None


def test_bakim_isareti_home_basarisi_olmadan(home: SahteHome, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(y.BAKIM_ENV, y.BAKIM_HOME_BEKLENIYOR)
    home.kapali = True
    durum.yenile("core-api")  # LKG yok, Home yok
    assert durum.bakim_nedeni() == "home_bekleniyor"


def test_env_kipinde_bakim_yok(monkeypatch: pytest.MonkeyPatch) -> None:
    durum.reset()
    monkeypatch.delenv("CONFIG_SOURCE", raising=False)
    monkeypatch.setenv(y.BAKIM_ENV, y.BAKIM_HOME_BEKLENIYOR)
    assert durum.bakim_nedeni() is None


@pytest.mark.parametrize(
    ("yontem", "yol", "engel"),
    [
        ("GET", "/requirements", False),
        ("GET", "/health", False),
        ("GET", "/auth/me", False),
        ("POST", "/requirements/import", True),
        ("PATCH", "/settings", True),
        ("DELETE", "/test-data/1", True),
        ("PUT", "/automation-settings/x", True),
        ("POST", "/auth/logout", False),
        ("POST", "/auth/login", True),
        ("GET", "/auth/aiprobe/login", True),
        ("GET", "/auth/aiprobe/callback", True),
        ("POST", "/auth/aiprobe/rol-sec", True),
    ],
)
def test_bakim_ara_katmani_kurallari(yontem: str, yol: str, engel: bool) -> None:
    assert engellenir_mi(yontem, yol) is engel


def test_bakim_ara_katmani_503(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()

    @app.get("/oku")
    def oku() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/yaz")
    def yaz() -> dict[str, bool]:
        return {"ok": True}

    app.add_middleware(BakimKipi)
    c = TestClient(app)
    neden: list[str | None] = [None]
    monkeypatch.setattr(durum, "bakim_nedeni", lambda: neden[0])
    assert c.post("/yaz").status_code == 200
    neden[0] = "lkg_suresi_doldu"
    r = c.post("/yaz")
    assert r.status_code == 503 and r.json()["kod"] == KOD == "home_unavailable_maintenance"
    assert "AI Probe bekleniyor" in r.json()["detail"] and r.headers["retry-after"] == "60"
    assert c.get("/oku").status_code == 200


# ------------------------------------------------------------------ L4 / L5: installs


def _ap(modes: dict[str, str] | None = None, state: str = "shadow") -> dict[str, object]:
    return {
        "tp": {"state": "on", "observed_state": "active"},
        "ap": {"state": state, "observed_state": "active", "desired_state": "enabled",
               "modes": modes or {"guard.requirement": "observe"}, "consent": True,
               "guard_endpoint": "https://ap.example.test/v1/guard", "install_id": "i1",
               "generation": 3},
    }  # fmt: skip


def test_installs_proje_bazinda_ve_calisma_aninda(home: SahteHome) -> None:
    home.yanit = ornek_yanit(installs=_ap())
    durum.yenile("core-api")
    v = installs.installs_ap()
    assert v["kurulu"] and v["state"] == "shadow" and v["consent"] is True
    assert v["modes"] == {"guard.requirement": "observe"} and v["generation"] == 3
    assert installs.ap_etkin()
    # installs env görünümüne girmez (registry anahtarı değil).
    assert not any("INSTALL" in k or k.startswith("TP_AP_") for k in os.environ if k in home.yanit)
    # Home'da Guard kipi değişti: yeniden başlatma olmadan bir sonraki yenilemede etkili.
    home.yanit = ornek_yanit(etag="v2", installs=_ap({"guard.requirement": "enforce"}, "enforce"))
    durum.yenile("core-api")
    v = installs.installs_ap()
    assert v["state"] == "enforce" and v["modes"]["guard.requirement"] == "enforce"
    assert "installs" not in durum.ozet()["bekleyen"]


def test_installs_iki_proje_farkli_gorunum(home: SahteHome) -> None:
    home.yanit = ornek_yanit(installs=_ap())
    home.projeler["ddddeeeeffff"] = ornek_yanit(
        project={"pid": "ddddeeeeffff", "features": {"web": True}, "products": ["tp"]},
        installs={"tp": {"state": "on"}}, etag="p2",
    )  # fmt: skip
    durum.yenile("core-api")
    assert installs.installs_ap("aaaabbbbcccc")["state"] == "shadow"
    assert installs.installs_ap("ddddeeeeffff") == {**installs.installs_ap("ddddeeeeffff"),
                                                    "kurulu": False, "state": "off"}  # fmt: skip


def test_l5_ap_kurulu_degilken_tp_akislari_kirilmaz(home: SahteHome) -> None:
    """Home+TP: projede AP yok (installs.ap yok) → `off`; TP özellikleri ve env görünümü aynı."""
    home.yanit = ornek_yanit(installs={"tp": {"state": "on", "observed_state": "active"}})
    home.yanit["project"]["products"] = ["tp"]
    d = durum.yenile("core-api")
    assert d.kaynak == "home"
    v = installs.installs_ap()
    assert v["kurulu"] is False and v["state"] == "off" and v["modes"] == {}
    assert not installs.ap_etkin()
    assert durum.ozellik_acik("web") and os.environ["TP_DENETIM_KAPISI"] == "on"
    # Eski Home (installs bloğu hiç yok) ve env kipi de aynı: off.
    home.yanit = ornek_yanit(etag="v3")
    durum.yenile("core-api")
    assert installs.installs_ap()["state"] == "off"


def test_installs_env_kipinde_ve_reddedilince_off(home: SahteHome, monkeypatch: pytest.MonkeyPatch) -> None:
    home.yanit = ornek_yanit(installs=_ap())
    durum.yenile("core-api")
    home.durum = 403
    home.proje_durum["aaaabbbbcccc"] = 403
    durum.yenile("core-api")
    assert installs.installs_ap()["state"] == "off"
    monkeypatch.delenv("CONFIG_SOURCE")
    assert installs.installs_ap()["state"] == "off" and installs.installs() == {}


def test_installs_gecersiz_degerler_normalize(home: SahteHome) -> None:
    home.yanit = ornek_yanit(installs={"ap": {"state": "UÇUK", "modes": {"a": 1, "b": "observe"},
                                              "consent": "true", "generation": True}})  # fmt: skip
    durum.yenile("core-api")
    v = installs.installs_ap()
    assert v["state"] == "off" and v["modes"] == {"b": "observe"}
    assert v["consent"] is False and v["generation"] is None
