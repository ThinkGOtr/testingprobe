"""B22: kırarak doğrulamada mutasyon testin uygulama alanına göre seçilir; uygun mutasyon yoksa
"uygulanamaz" (zayıf değil). Önceden tek mutasyon `BREAK_CAMPAIGN`'dı: giriş testi yeşil kalıp
yanıltıcı "Zayıf test" rozeti alıyordu."""

# ruff: noqa: F811  (paylaşılan `muhendis` fikstürü)
from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, update

from tests.unit.features.codegen.conftest import ASSERT_MSG, gecti, kirmizi
from tests.unit.features.codegen.test_flow import muhendis, script_of, uret  # noqa: F401
from tp_core.features.codegen import kirma, service
from tp_core.models import StepMapping, session_scope

from .conftest import run_jobs


def test_mutasyon_secimi_alana_gore() -> None:
    assert kirma.mutasyon_sec(["goto", "login", "expectLoggedIn"]) == ["giris_karsilama_adi"]
    assert kirma.mutasyon_sec(["expect_login_error"]) == ["giris_hata_mesaji"]  # Python adı
    assert kirma.mutasyon_sec(["ExpectFreeQuantity"]) == ["break_campaign"]  # C# adı
    # Uygulama (Appium) ekran nesneleri Türkçe adlıdır.
    assert kirma.mutasyon_sec(["girisYap", "dogrulaGirisYapildi"]) == ["giris_karsilama_adi"]
    assert kirma.mutasyon_sec(["dogrula_bedava_adet"]) == ["break_campaign"]
    # Önce her doğrulamanın ilk mutasyonu, sonra yedekleri; tekrarsız, en çok MAKS_MUTASYON.
    assert kirma.mutasyon_sec(["expectTotal", "expectMinOrderWarning", "expectLoggedIn"]) == [
        "break_campaign",
        "min_siparis_1000",
        "giris_karsilama_adi",
    ]
    assert kirma.mutasyon_sec(["expectTotal"]) == ["break_campaign", "fiyat_p004_31"]
    # Kurala bağlı olmayan doğrulamalar: mutasyon yok → uygulanamaz.
    assert kirma.mutasyon_sec(["goto", "expectOnLoginPage", "expectCartCount"]) == []
    assert kirma.toolchain_secenekleri("break_campaign") == (True, None)
    assert kirma.toolchain_secenekleri("giris_hata_mesaji") == (False, "giris_hata_mesaji")


def test_kaynak_yedegi() -> None:
    kod = "await loginPage.login(u, p);\nawait loginPage.expectLoggedIn(dealer.name);"
    assert kirma.mutasyon_sec(kirma.kaynak_metotlari(kod)) == ["giris_karsilama_adi"]


def test_mutasyonlar_demo_uygulamada_tanimli() -> None:
    """Seçilebilen her `TP_FAULT` kodu demo uygulamanın `/test/break` uçunca kabul edilir."""
    from pathlib import Path

    faults = (
        Path(__file__).resolve().parents[5] / "demo-app/api/src/demoapp_api/faults.py"
    ).read_text(encoding="utf-8")
    for kod in kirma.MUTASYONLAR:
        if kod != kirma.KAMPANYA:
            assert f'"{kod}"' in faults, kod
    for liste in kirma.METOT_MUTASYONLARI.values():
        assert set(liste) <= set(kirma.MUTASYONLAR)


def _metotlari_degistir(sid: str, metot: str) -> None:
    with session_scope() as s:
        s.execute(update(StepMapping).where(StepMapping.script_id == sid).values(po_metodu=metot))


def test_uygun_mutasyon_yoksa_uygulanamaz_zayif_degil(
    api: TestClient, engine: Engine, codegen: Any, hazir: dict[str, Any], muhendis: Any
) -> None:
    sid = uret(api, [hazir["cases"][2]])["script_ids"][0]
    run_jobs(engine)
    _metotlari_degistir(sid, "expectOnLoginPage")  # yalnız sayfa doğrulaması
    onceki = len(codegen.toolchain.checks())
    r = api.post(f"/scripts/{sid}/break-verify")
    assert r.status_code == 202, r.text
    assert r.json()["durum"] == "not_applicable"
    run_jobs(engine)
    assert len(codegen.toolchain.checks()) == onceki  # hiç koşu yok
    sc, cg = script_of(sid)
    assert cg.break_durum == "not_applicable" and sc.zayif_test is False
    d = api.get(f"/scripts/{sid}").json()
    assert d["break_verify"]["durum"] == "not_applicable" and d["break_verify"]["asamalar"] == []
    assert not any("Zayıf" in u for u in d["uyarilar"])
    assert any("uygulanamaz" in u for u in d["uyarilar"])
    gerekce = service.merge_kabul_gerekceleri(sc, cg)
    assert len(gerekce) == 1 and "uygulanamaz" in gerekce[0] and "Zayıf" not in gerekce[0]


def test_giris_testi_giris_mutasyonuyla_kirilir(
    api: TestClient, engine: Engine, codegen: Any, hazir: dict[str, Any], muhendis: Any
) -> None:
    sid = uret(api, [hazir["cases"][2]])["script_ids"][0]
    run_jobs(engine)
    _metotlari_degistir(sid, "expectLoggedIn")
    codegen.toolchain.kirik.append(kirmizi(ASSERT_MSG, "assertion", n=1))
    r = api.post(f"/scripts/{sid}/break-verify")
    assert r.status_code == 202 and "Giriş: karşılama adı yanlış" in r.json()["mesaj"]
    run_jobs(engine)
    sc, cg = script_of(sid)
    assert cg.break_durum == "passed" and sc.zayif_test is False
    kirik = codegen.toolchain.checks()[-2]
    assert kirik["fault"] == "giris_karsilama_adi" and kirik["env"] == {}
    assert sc.kirma_dogrulama["mutasyonlar"] == [
        {"kod": "giris_karsilama_adi", "ad": "Giriş: karşılama adı yanlış", "sonuc": "yakalandi"}
    ]
    # B27: kırık aşama hangi mutasyonla koştuğunu taşır (portal orta adım etiketi).
    kirik_asama = next(a for a in sc.kirma_dogrulama["asamalar"] if a["ad"] == "broken")
    assert kirik_asama["mutasyon"] == "giris_karsilama_adi"
    assert kirik_asama["mutasyon_ad"] == "Giriş: karşılama adı yanlış"
    bv = api.get(f"/scripts/{sid}").json()["break_verify"]
    assert next(a for a in bv["asamalar"] if a["ad"] == "broken")["mutasyon_ad"] == (
        "Giriş: karşılama adı yanlış"
    )
    # Bayraksız aşamalara mutasyon yazılmaz.
    assert all("mutasyon" not in a for a in bv["asamalar"] if a["ad"] != "broken")


def test_tum_mutasyonlarda_yesil_kalan_test_zayif(
    api: TestClient, engine: Engine, codegen: Any, hazir: dict[str, Any], muhendis: Any
) -> None:
    """Alana ve veriye uygun mutasyonların hepsi denenir; uygulanabilirliği kesin bir mutasyonda
    yeşil kalırsa zayıf. Golden test kampanyalı ürünü (P-001) kullanır, P-004'ü kullanmaz:
    fiyat mutasyonu (P-004) testin verisine uygulanamaz, denenmez (review Ö3)."""
    sid = uret(api, [hazir["cases"][2]])["script_ids"][0]
    run_jobs(engine)
    _metotlari_degistir(sid, "expectTotal")
    codegen.toolchain.kirik += [gecti(1)]
    api.post(f"/scripts/{sid}/break-verify")
    run_jobs(engine)
    sc, cg = script_of(sid)
    assert cg.break_durum == "weak" and sc.zayif_test is True
    kontroller = codegen.toolchain.checks()[-3:]  # taban, kampanya, yeşil
    assert kontroller[1]["env"] == {"BREAK_CAMPAIGN": "1"} and "fault" not in kontroller[1]
    assert sc.kirma_dogrulama["mutasyonlar"] == [
        {"kod": "break_campaign", "ad": kirma.ad("break_campaign"), "sonuc": "yesil"}
    ]


def test_veriye_gore_uygulanabilirlik() -> None:
    """Review Ö3(a): ürüne bağlı mutasyonlar testin verisindeki ürünlere göre süzülür."""
    assert kirma.urunler(["cart.add('P-004', 2)"]) == {"P-004"}
    assert kirma.urunler(['["Portakal Gazozu 1L", 7]', "Şeftalili Soğuk Çay"]) == {
        "P-001",
        "P-004",
    }
    assert kirma.urunler(["sepet.ekle(urun, 3)"]) == frozenset()
    yalniz_p003 = frozenset({"P-003"})
    # Kampanya ürünü ya da P-004 sepette yoksa tutar doğrulamasına mutasyon uygulanamaz.
    assert kirma.mutasyon_sec(["expectTotal", "expectLineTotal"], yalniz_p003) == []
    assert kirma.mutasyon_sec(["expectProductPrice"], frozenset({"P-002"})) == []
    assert kirma.mutasyon_sec(["expectTotal"], frozenset({"P-004"})) == ["fiyat_p004_31"]
    assert kirma.mutasyon_sec(["expectCampaign"], frozenset({"P-002"})) == ["kampanya_urunu_p002"]
    # Ürün belirlenemiyorsa denenir (uygulanabilirlik bilinmiyor).
    assert kirma.mutasyon_sec(["expectTotal"]) == ["break_campaign", "fiyat_p004_31"]
    assert kirma.uygulanabilir("fiyat_p004_31", frozenset()) is None
    assert kirma.uygulanabilir("fiyat_p004_31", yalniz_p003) is False
    assert kirma.uygulanabilir("break_campaign", frozenset({"P-001"})) is True
    assert kirma.uygulanabilir("min_siparis_1000", yalniz_p003) is None
    assert kirma.uygulanabilir("giris_hata_mesaji", frozenset()) is True


def _icerigi_degistir(sid: str, icerik: str) -> None:
    from tp_core.models import Script

    with session_scope() as s:
        s.execute(update(Script).where(Script.id == sid).values(icerik=icerik))
        s.execute(update(StepMapping).where(StepMapping.script_id == sid).values(argumanlar=[]))


def test_verideki_urune_uymayan_mutasyon_denenmez_uygulanamaz(
    api: TestClient, engine: Engine, codegen: Any, hazir: dict[str, Any], muhendis: Any
) -> None:
    """Review Ö3(a): P-004 içermeyen testte fiyat doğrulaması → fiyat mutasyonu uygulanamaz;
    koşu yapılmaz, zayıf sayılmaz."""
    sid = uret(api, [hazir["cases"][2]])["script_ids"][0]
    run_jobs(engine)
    _metotlari_degistir(sid, "expectProductPrice")
    _icerigi_degistir(sid, "await cart.add('P-002', 3);\nawait cart.expectProductPrice(15);")
    onceki = len(codegen.toolchain.checks())
    r = api.post(f"/scripts/{sid}/break-verify")
    assert r.status_code == 202 and r.json()["durum"] == "not_applicable"
    run_jobs(engine)
    assert len(codegen.toolchain.checks()) == onceki
    sc, cg = script_of(sid)
    assert cg.break_durum == "not_applicable" and sc.zayif_test is False


def test_urunu_belirsiz_testte_yesil_kalan_mutasyon_etkisiz_zayif_degil(
    api: TestClient, engine: Engine, codegen: Any, hazir: dict[str, Any], muhendis: Any
) -> None:
    """Review Ö3(a): testin ürünleri belirlenemiyor; denenen mutasyonlarda yeşil kalmak zayıflık
    kanıtı değildir → "mutasyon etkisiz/uygulanamaz" (zayıf sayılmaz, aşamalar görünür)."""
    sid = uret(api, [hazir["cases"][2]])["script_ids"][0]
    run_jobs(engine)
    _metotlari_degistir(sid, "expectTotal")
    _icerigi_degistir(sid, "await cart.addFirst(adet);\nawait cart.expectTotal(toplam);")
    codegen.toolchain.kirik += [gecti(1), gecti(1)]
    api.post(f"/scripts/{sid}/break-verify")
    run_jobs(engine)
    sc, cg = script_of(sid)
    assert cg.break_durum == "not_applicable" and sc.zayif_test is False
    assert "etkisiz" in sc.kirma_dogrulama["neden"]
    assert [m["sonuc"] for m in sc.kirma_dogrulama["mutasyonlar"]] == ["etkisiz", "etkisiz"]
    d = api.get(f"/scripts/{sid}").json()
    assert d["break_verify"]["durum"] == "not_applicable"
    assert [a["ad"] for a in d["break_verify"]["asamalar"]] == ["baseline", "broken", "restored"]
    assert not any("Zayıf" in u for u in d["uyarilar"])
