"""B26b: ajan giriş sayfasında kaldığı halde giriş adımını "doğrulandı" işaretlerse deterministik
koruma (`service.giris_sayfasinda_kaldi`) adımı doğrulanmamış sayar ve açık bulgu üretir."""

from __future__ import annotations

import json
from typing import Any

from tests.unit.features.codegen.test_checks import RULES, golden_mapping
from tests.unit.features.codegen.test_review_fixes3 import GirisSayfasi
from tp_core.features.codegen import service
from tp_core.features.codegen.browser import (
    AgentBrowser,
    AgentConfig,
    AracSonucu,
    parola_alani_gorunur,
)

f = service.giris_sayfasinda_kaldi


def _ok(url: str | None, arac: str = "browser_click", parola: bool | None = True) -> AracSonucu:
    return AracSonucu(arac, True, None, url, parola)


def _adimlar(
    *urller: str | None, parola: bool | None = True
) -> list[tuple[int, str, bool, AracSonucu | None]]:
    """Varsayılan: her sonuç snapshot taşır ve sayfada parola alanı görünür."""
    return [(i + 1, "browser_click", True, _ok(u, parola=parola)) for i, u in enumerate(urller)]


def _pozitif() -> dict[str, Any]:
    return json.loads(json.dumps(golden_mapping(1)))  # S1 goto, S2 login, S3 addToCart


def test_giris_sonrasi_giris_sayfasinda_kaldi_bulgu() -> None:
    # 1 goto (/giris), 2 kullanıcı adı, 3 parola, 4 Giriş yap, 5 snapshot: hepsi /giris.
    adimlar = _adimlar("/giris", "/giris", "/giris", "/giris?hata=1", "/giris/")
    neden = f(_pozitif(), adimlar, [3])
    assert neden is not None
    assert "Giriş adımı (S2) doğrulandı işaretli ama sayfa giriş ekranında kaldı (/giris)" in neden
    assert "Locator" not in neden


def test_ayni_adres_parola_alani_yoksa_bulgu_yok() -> None:
    # Tek sayfalı uygulama: "/" hem giriş hem ana sayfa; giriş sonrası parola alanı kayboldu.
    adimlar = _adimlar("/", "/", "/", "/", parola=False)
    assert f(_pozitif(), adimlar, [3]) is None
    # İçerik bilgisi yok (hiçbir sonuç snapshot taşımıyor): bulgu yok.
    assert f(_pozitif(), _adimlar("/", "/", "/", "/", parola=None), [3]) is None
    # Son içerikli sonuç belirleyicidir: önce alan görünüp son snapshot'ta kaybolduysa bulgu yok.
    adimlar = [*_adimlar("/", "/", "/", "/"), (5, "browser_snapshot", True, _ok("/", parola=False))]
    assert f(_pozitif(), adimlar, [3]) is None
    # Son sonuç içeriksiz (tıklama), ondan önceki snapshot'ta parola alanı var: bulgu.
    adimlar = [*_adimlar("/", "/", "/", "/"), (5, "browser_click", True, _ok("/", parola=None))]
    assert f(_pozitif(), adimlar, [3]) is not None


def test_ayni_adres_parola_alani_varsa_bulgu() -> None:
    neden = f(_pozitif(), _adimlar("/", "/", "/", "/"), [3])
    assert neden is not None and "parola alanı hâlâ görünüyor" in neden


def test_snapshotta_parola_alani_tanima() -> None:
    assert parola_alani_gorunur(['- textbox "Parola" [ref=e8]'])
    assert parola_alani_gorunur(['- textbox "Password" [ref=e3]'])
    assert parola_alani_gorunur(['- textbox "Gizli" [password] [ref=e4]'])
    assert not parola_alani_gorunur(['- textbox "Kullanıcı adı" [ref=e7]', '- heading "Katalog"'])
    # Görünen metin işareti sahteleyemez; parola adı geçen başlık alan değildir.
    assert not parola_alani_gorunur(["- paragraph [ref=e5]: [password]", '- heading "Parola"'])


def test_basarili_giris_katalog_bulgu_yok() -> None:
    basarili = _adimlar("/giris", "/giris", "/giris", "/katalog", "/katalog")
    assert f(_pozitif(), basarili, [3]) is None
    # Giriş sayfasından bir kez çıkılıp dönülmesi (ör. çıkış) belirsizdir: bulgu yok.
    assert f(_pozitif(), _adimlar("/giris", "/giris", "/giris", "/katalog", "/giris"), [3]) is None


def test_adres_bilgisi_yoksa_bulgu_yok() -> None:
    # Parola yazımının adresi yok / sonrasında adresli sonuç yok / parola yazımı hiç yok.
    assert f(_pozitif(), _adimlar("/giris", "/giris", None, "/giris"), [3]) is None
    assert f(_pozitif(), _adimlar("/giris", "/giris", "/giris", None), [3]) is None
    assert f(_pozitif(), _adimlar("/giris", "/giris", "/giris", "/giris"), []) is None
    # Parola yazımı başarısız (ör. çözülmemiş atıf araç katmanında reddedildi): bulgu yok.
    kotu = [(1, "browser_type", True, AracSonucu("browser_type", False, "hata", "/giris"))]
    assert f(_pozitif(), [*kotu, (2, "browser_click", True, _ok("/giris"))], [1]) is None


def test_dogrulanmamis_giris_ya_da_giris_adimi_yoksa_bulgu_yok() -> None:
    adimlar = _adimlar("/giris", "/giris", "/giris", "/giris")
    cikti = _pozitif()
    for m in cikti["step_mapping"]:
        if m["method"] == "login":
            m["verified"] = False
    assert f(cikti, adimlar, [3]) is None
    cikti["step_mapping"] = [m for m in cikti["step_mapping"] if m["method"] != "login"]
    assert f(cikti, adimlar, [3]) is None


def test_negatif_giris_case_muaf() -> None:
    # TPD-4 C2: hatalı parola → expectLoginError + expectOnLoginPage; giriş sayfasında kalmak doğru.
    golden = RULES / "replay/verify_and_map/golden/TPD-4-C2.json"
    negatif = json.loads(golden.read_text("utf-8"))["output"]
    adimlar = _adimlar("/giris", "/giris", "/giris", "/giris")
    assert f(negatif, adimlar, [3]) is None
    # Yalnız giriş sayfası nesnesinde (oturum açıldığını söylemeyen) bir doğrulama: belirsiz → muaf.
    negatif["expects"] = [{"po": "LoginPage", "method": "expectBanner", "args": []}]
    assert f(negatif, adimlar, [3]) is None
    # Oturum açıldı doğrulaması muafiyet değildir.
    negatif["expects"] = [{"po": "LoginPage", "method": "expectLoggedIn", "args": ["Bayi"]}]
    assert f(negatif, adimlar, [3]) is not None


def test_diger_dillerin_giris_metotlari() -> None:
    adimlar = _adimlar("/giris", "/giris", "/giris", "/giris")
    for metot in ("girisYap", "giris_yap"):
        cikti = _pozitif()
        for m in cikti["step_mapping"]:
            if m["method"] == "login":
                m["method"] = metot
        assert f(cikti, adimlar, [3]) is not None


def test_gercek_tarayici_sonuclariyla_uctan_uca() -> None:
    """Sahte MCP (yalnız bayi3/Demo123! kataloğa geçer) üstünde AgentBrowser'ın gerçek
    `AracSonucu` adresleri ve servisin parola yazımı tanıma kuralı."""

    def kos(parola: str) -> str | None:
        page = GirisSayfasi()
        agent = AgentBrowser(
            page,
            config=AgentConfig(agent_dealer="bayi3", agent_password="Demo123!"),
            case_dealers=["bayi1"],
            case_passwords=["Demo123!"],
        )
        cagrilar: list[tuple[str, dict[str, Any]]] = [
            ("browser_navigate", {"url": agent.config.demo_web_url + "/giris"}),
            (
                "browser_type",
                {
                    "element": "Kullanıcı adı",
                    "target": '[data-testid="login-username"]',
                    "text": "bayi1",
                },
            ),
            (
                "browser_type",
                {"element": "Parola", "target": '[data-testid="login-password"]', "text": parola},
            ),
            ("browser_click", {"element": "Giriş yap", "target": '[data-testid="login-submit"]'}),
            ("browser_snapshot", {}),
        ]
        adimlar: list[tuple[int, str, bool, AracSonucu | None]] = []
        yazimlar: list[int] = []
        for n, (ad, arg) in enumerate(cagrilar, 1):
            agent(ad, dict(arg))
            adimlar.append((n, ad, True, agent.pop_sonuc()))
            if ad == agent.TYPE_TOOL and agent._parola_mi(arg):
                yazimlar.append(n)
        assert yazimlar == [3]
        return f(_pozitif(), adimlar, yazimlar)

    assert kos("Demo123!") is None
    neden = kos("Yanlis123!")
    assert neden is not None and "(/giris)" in neden
