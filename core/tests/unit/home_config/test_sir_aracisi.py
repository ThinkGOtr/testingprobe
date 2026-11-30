"""AP-ÜRÜNLEŞTİRME G5 — `.env` sırlarının Home sır aracısından çözümü (`POST /v1/secrets/access`).

Kararlar: 200 → değer; 403 (her kod) ve `404 secret_not_in_scope` → fail-closed (değer yazılmaz,
doğrudan Secret Manager'a DÜŞÜLMEZ, çözülemeyen listesine); uç yok (404 `error`'suz / 405) ve
ağ/5xx → `TP_SECRET_BROKER=on`'da doğrudan Secret Manager (G9'a kadar) + log, `only`'de geri dönüş
yok, `off`'ta doğrudan Secret Manager. Değer hiçbir zaman loglanmaz/yazdırılmaz.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from tests.unit.home_config.sahte_home import HOME, REF, SM_PROJESI, SahteHome
from tp_core.home_config import __main__ as cli
from tp_core.home_config import yukleyici as y

PID = "aaaabbbbcccc"


@dataclass
class AraciliHome:
    """SahteHome + `/v1/secrets/access`. `kip`: `var` (uç var), `yok404`, `yok405`, `kapali`, 5xx."""

    taban: SahteHome = field(default_factory=SahteHome)
    kip: str = "var"
    durum: int = 200
    hata: str | None = None
    degerler: dict[str, str] = field(default_factory=lambda: {REF: "araci-degeri"})
    istekler: list[dict[str, Any]] = field(default_factory=list)

    def __call__(
        self, yontem: str, url: str, basliklar: Mapping[str, str], govde: bytes | None, t: float
    ) -> y.HttpYanit:
        if urlsplit(url).path != "/v1/secrets/access":
            return self.taban(yontem, url, basliklar, govde, t)
        istek = json.loads(govde or b"{}")
        self.istekler.append({"yontem": yontem, "auth": basliklar.get("Authorization"), **istek})
        if self.kip == "kapali":
            raise y.Ulasilamaz("ağ")
        if self.kip == "yok404":
            return y.HttpYanit(404, {}, b'{"detail":"Not Found"}')
        if self.kip == "yok405":
            return y.HttpYanit(405, {}, b'{"detail":"Method Not Allowed"}')
        if self.durum != 200:
            govde_ = {"error": self.hata, "message": "x"} if self.hata else {}
            return y.HttpYanit(self.durum, {}, json.dumps(govde_).encode())
        deger = self.degerler[istek["ref"]]
        return y.HttpYanit(
            200, {}, json.dumps({"key": "tp.jira.read_token", "value": deger,
                                 "max_cache_s": 900}).encode()
        )  # fmt: skip

    def sm_sayisi(self) -> int:
        return sum(
            1 for _m, u, _h, _b in self.taban.istekler
            if urlsplit(u).netloc == "secretmanager.googleapis.com"
        )  # fmt: skip


def _cozucu(home: AraciliHome, kip: str = "on") -> y.SirAracisiCozucu:
    yedek = y.SecretManagerCozucu(lambda: "at", home, SM_PROJESI)
    return y.SirAracisiCozucu(
        HOME, PID, lambda aud: f"id:{aud}", http=home, yedek=yedek, kip=kip, sir_projesi=SM_PROJESI
    )


def test_araci_200_degeri_ve_istek_bicimi() -> None:
    home = AraciliHome()
    assert _cozucu(home)(REF) == "araci-degeri"
    assert home.istekler == [
        {"yontem": "POST", "auth": f"Bearer id:{HOME}", "project": PID, "ref": REF,
         "purpose": "tp-boot-env"},
    ]  # fmt: skip
    assert home.sm_sayisi() == 0  # doğrudan okuma yok


@pytest.mark.parametrize(
    ("durum", "hata"),
    [
        (403, "not_consumer"),
        (403, "consent_missing"),
        (403, "connection_not_allowed"),
        (403, "product_disabled"),
        (404, "secret_not_in_scope"),
    ],
)
def test_karar_reddi_fail_closed_geri_donus_yok(durum: int, hata: str) -> None:
    home = AraciliHome(durum=durum, hata=hata)
    c = _cozucu(home)
    with pytest.raises(y.AraciReddi) as e:
        c(REF)
    assert e.value.kod == hata and e.value.durum == durum
    assert home.sm_sayisi() == 0, "aracı reddinde doğrudan Secret Manager'a düşülmemeli"
    assert c.reddedilen and not c.geri_donus


@pytest.mark.parametrize("kip", ["yok404", "yok405", "kapali"])
def test_uc_yok_ya_da_ag_hatasi_on_kipinde_dogrudan_okuma(
    kip: str, caplog: pytest.LogCaptureFixture
) -> None:
    home = AraciliHome(kip=kip)
    c = _cozucu(home, "on")
    with caplog.at_level(logging.WARNING, logger="tp_core.home_config"):
        assert c(REF) == "gizli-deger"  # SahteHome'un Secret Manager değeri
    assert home.sm_sayisi() == 1 and len(c.geri_donus) == 1
    assert "doğrudan Secret Manager" in caplog.text
    assert "gizli-deger" not in caplog.text


@pytest.mark.parametrize("durum", [500, 502, 503, 429])
def test_home_5xx_on_kipinde_dogrudan_okuma(durum: int) -> None:
    home = AraciliHome(durum=durum, hata="secret_read_failed")
    assert _cozucu(home, "on")(REF) == "gizli-deger"
    assert home.sm_sayisi() == 1


@pytest.mark.parametrize("kip", ["yok404", "kapali"])
def test_only_kipinde_geri_donus_yok(kip: str) -> None:
    home = AraciliHome(kip=kip)
    with pytest.raises(y.Ulasilamaz):
        _cozucu(home, "only")(REF)
    assert home.sm_sayisi() == 0


@pytest.mark.parametrize(("durum", "hata"), [(400, "bad_request"), (401, "invalid_caller"),
                                             (404, "not_found")])  # fmt: skip
def test_diger_4xx_geri_donussuz_ret(durum: int, hata: str) -> None:
    """Yapılandırma hatası (400/401, `error`'lu 404) doğrudan okumayla örtülmez."""
    home = AraciliHome(durum=durum, hata=hata)
    with pytest.raises(y.Reddedildi) as e:
        _cozucu(home, "on")(REF)
    assert not isinstance(e.value, y.AraciReddi)
    assert home.sm_sayisi() == 0


def test_gecersiz_referans_araciya_gonderilmez() -> None:
    home = AraciliHome()
    with pytest.raises(y.Reddedildi):
        _cozucu(home)("projects/baska/secrets/x/versions/1")
    assert home.istekler == []


def test_bayrak_kipi_ve_kurucu() -> None:
    assert y.sir_aracisi_kipi({}) == "on"
    assert y.sir_aracisi_kipi({"TP_SECRET_BROKER": "ONLY"}) == "only"
    assert y.sir_aracisi_kipi({"TP_SECRET_BROKER": "off"}) == "off"
    assert y.sir_aracisi_kipi({"TP_SECRET_BROKER": "x"}) == "on"
    env = {"AIPROBE_HOME_RUN_URL": HOME, "SECRETS_PROJECT": SM_PROJESI}
    c = y.sir_cozucu_kur(env, PID, lambda a: "id", lambda: "at")
    assert isinstance(c, y.SirAracisiCozucu) and c.kip == "on"
    c = y.sir_cozucu_kur({**env, "TP_SECRET_BROKER": "off"}, PID, lambda a: "id", lambda: "at")
    assert isinstance(c, y.SecretManagerCozucu)
    # Home'un env görünümü bayrağı değiştiremez (korunan).
    assert y.korunan_mi("TP_SECRET_BROKER") and y.korunan_mi("TP_BAKIM_KIPI")


# ------------------------------------------------------------------ açılış CLI'si (.env)


def _home_env(tmp_path: Path, ek: str = "") -> Path:
    env = tmp_path / ".env"
    env.write_text(
        "CONFIG_SOURCE=home\nTP_HOME_PROJECT=aaaabbbbcccc\n"
        f"AIPROBE_HOME_RUN_URL={HOME}\nSECRETS_PROJECT={SM_PROJESI}\n"
        "JIRA_PROJECT=ESKI\n" + ek
    )
    os.chmod(env, 0o600)
    return env


def test_cli_sirri_aracidan_yazar(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = _home_env(tmp_path)
    home = AraciliHome()
    rc = cli.calistir(str(env), str(tmp_path / "l.json"), http=home,
                      kimlik=y.MetadataKimligi(home))  # fmt: skip
    assert rc == 0
    assert y.env_metni_coz(env.read_text())["JIRA_READ_TOKEN"] == "araci-degeri"
    assert home.sm_sayisi() == 0
    cikti = capsys.readouterr()
    assert "araci-degeri" not in cikti.out + cikti.err
    assert "sir_kaynagi=araci-on" in cikti.out and "geri_donus=0" in cikti.out


def test_cli_araci_reddinde_deger_yazilmaz(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _home_env(tmp_path)
    home = AraciliHome(durum=403, hata="not_consumer")
    rc = cli.calistir(str(env), str(tmp_path / "l.json"), http=home,
                      kimlik=y.MetadataKimligi(home))  # fmt: skip
    assert rc == 0
    sonuc = y.env_metni_coz(env.read_text())
    assert "JIRA_READ_TOKEN" not in sonuc
    assert home.sm_sayisi() == 0
    err = capsys.readouterr().err
    assert "sır aracısı reddi" in err and "çözülemeyen" in err and "gizli-deger" not in err


def test_cli_eski_home_ucu_yok_geri_donus(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = _home_env(tmp_path)
    home = AraciliHome(kip="yok404")
    rc = cli.calistir(str(env), str(tmp_path / "l.json"), http=home,
                      kimlik=y.MetadataKimligi(home))  # fmt: skip
    assert rc == 0
    assert y.env_metni_coz(env.read_text())["JIRA_READ_TOKEN"] == "gizli-deger"
    cikti = capsys.readouterr()
    assert "geri_donus=1" in cikti.out and "gizli-deger" not in cikti.out + cikti.err


def test_cli_broker_off_dogrudan(tmp_path: Path) -> None:
    env = _home_env(tmp_path, "TP_SECRET_BROKER=off\n")
    home = AraciliHome()
    rc = cli.calistir(str(env), str(tmp_path / "l.json"), http=home,
                      kimlik=y.MetadataKimligi(home))  # fmt: skip
    assert rc == 0 and home.istekler == [] and home.sm_sayisi() == 1
    assert y.env_metni_coz(env.read_text())["JIRA_READ_TOKEN"] == "gizli-deger"
