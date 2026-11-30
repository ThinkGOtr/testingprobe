"""011 K15: iki tur (tasarım modeli → Testçi onayı → case), otomatik review, denetim kapısı."""

from __future__ import annotations

from typing import Any

import pytest

from tp_rehearsal import steps
from tp_rehearsal.runner import PASS, Basarisiz

RID = "r1"


class Api:
    """Yol → yanıt (çağrılabilir: her okumada yeniden); POST'lar kaydedilir."""

    def __init__(self, yanitlar: dict[str, Any], postlar: dict[str, Any] | None = None) -> None:
        self.yanitlar = yanitlar
        self.post_yanitlari = postlar or {}
        self.postlar: list[tuple[str, str, Any]] = []

    def get(self, rol: str, yol: str) -> Any:
        y = self.yanitlar[yol]
        return y() if callable(y) else y

    def post(self, rol, yol, govde=None, beklenen=(200, 202)):
        self.postlar.append((rol, yol, govde))
        y = self.post_yanitlari.get(yol, {})
        return y() if callable(y) else y


def _model(durum: str = "draft", **ek: Any) -> dict[str, Any]:
    return {
        "id": "m1",
        "surum": 1,
        "durum": durum,
        "icerik_hash": "h1",
        "onaylanan_hash": "h1" if durum == "approved" else None,
        "uretim_modu": "replay",
        "sorunlar": [],
        "ozet": {"oge": steps.MODEL_OGE_SAYISI},
        "kararlar": [{"karar": "approve", "kullanici": "testci"}] if durum == "approved" else [],
        **ek,
    }


def _hazir(b, api):
    b.veri.update(req_id=RID, izinli_modlar={"replay"})
    b.api = api
    return b


def test_model_uret_iki_tur_govdesi_ve_kontroller(baglam):
    api = Api(
        {
            f"/requirements/{RID}": {"durum": "model_ready"},
            f"/requirements/{RID}/design-model": {
                "model": _model(),
                "case_uretimi_hazir": False,
                "engel": "Onaylı tasarım modeli yok",
            },
        },
        {f"/requirements/{RID}/generate-cases": {"kip": "iki_tur", "asama": "model"}},
    )
    b = _hazir(baglam(), api)
    steps.model_uret(b)
    assert api.postlar == [("testci", f"/requirements/{RID}/generate-cases", {"kip": "iki_tur"})]
    assert {k.sonuc for k in b.kontroller} == {PASS}
    assert b.veri["model"]["id"] == "m1"


def test_model_uret_oge_sayisi_sapinca_fail(baglam):
    api = Api(
        {
            f"/requirements/{RID}": {"durum": "model_ready"},
            f"/requirements/{RID}/design-model": {
                "model": _model(ozet={"oge": 17}),
                "case_uretimi_hazir": False,
            },
        },
        {f"/requirements/{RID}/generate-cases": {"kip": "iki_tur", "asama": "model"}},
    )
    with pytest.raises(Basarisiz, match="21 kapsam öğesi"):
        steps.model_uret(_hazir(baglam(), api))


def test_model_onayi_hash_ile_onaylar(baglam):
    durum = {"m": _model()}

    def onay():
        durum["m"] = _model("approved")
        # 011 K20: onay yanıtı tur 2'nin kendiliğinden başladığını söyler.
        return {
            "durum": "approved",
            "tur2_baslatildi": True,
            "tur2": {"kip": "iki_tur", "asama": "case", "uretim_no": 1},
            "tur2_engeli": None,
        }

    api = Api(
        {
            f"/requirements/{RID}/design-model": lambda: {
                "model": durum["m"],
                "case_uretimi_hazir": durum["m"]["durum"] == "approved",
            }
        },
        {"/design-models/m1/decision": onay},
    )
    b = _hazir(baglam(), api)
    b.veri["model"] = _model()
    steps.model_onayi(b)
    assert api.postlar == [
        ("testci", "/design-models/m1/decision", {"karar": "approve", "icerik_hash": "h1"})
    ]
    assert {k.sonuc for k in b.kontroller} == {PASS}


def test_case_review_skor_ve_mod(baglam):
    api = Api(
        {
            f"/requirements/{RID}/case-review": {
                "review": {
                    "durum": "tamamlandi",
                    "skor": steps.REVIEW_SKORU,
                    "mode": "replay",
                    "isteyen": "system",
                    "icerik": {},
                },
                "bayat": False,
                "calisiyor": False,
            }
        }
    )
    b = _hazir(baglam(), api)
    steps.case_review(b)
    assert {k.sonuc for k in b.kontroller} == {PASS}


def test_case_denetim_kabul_bekler_ve_gonderir(baglam):
    yol = f"/requirements/{RID}/case-audit"
    durum = {"gonderildi": False}

    def gorunum():
        if not durum["gonderildi"]:
            return {
                "kapi_acik": True,
                "yayin_engeli": "Denetim kararı yok",
                "gonder_engeli": None,
                "calisiyor": False,
                "denetim": None,
                "guncel_karar": None,
            }
        d = {
            "durum": "tamamlandi",
            "karar": "KABUL",
            "guncel": True,
            "icerik": {"mode": "replay"},
        }
        return {
            "kapi_acik": True,
            "yayin_engeli": None,
            "calisiyor": False,
            "denetim": d,
            "guncel_karar": d,
        }

    def gonder():
        durum["gonderildi"] = True
        return {"calisiyor": True}

    api = Api(
        {
            yol: gorunum,
            f"/publish/preview?requirement_id={RID}": {"kalemler": [{"islem": "blocked_gate"}]},
        },
        {yol: gonder},
    )
    b = _hazir(baglam(), api)
    steps.case_denetim(b)
    assert [p[1] for p in api.postlar] == [yol]
    assert {k.sonuc for k in b.kontroller} == {PASS}


def test_case_denetim_duzeltme_gerekli_fail(baglam):
    d = {"durum": "tamamlandi", "karar": "DÜZELTME_GEREKLİ", "guncel": True, "icerik": {}}
    api = Api(
        {
            f"/requirements/{RID}/case-audit": {
                "calisiyor": False,
                "denetim": d,
                "guncel_karar": d,
                "yayin_engeli": "DÜZELTME_GEREKLİ: x",
            }
        }
    )
    b = _hazir(baglam(kip="denetim"), api)
    with pytest.raises(Basarisiz, match="KABUL"):
        steps.case_denetim(b)


def test_adim_sirasi_iki_tur_review_denetim():
    nolar = [a.no for a in steps.adimlar()]
    i = nolar.index
    assert i("A5") < i("A6") < i("A7") < i("A8") < i("A9") < i("A10") < i("A11") < i("A12")
    adlar = {a.no: a.ad for a in steps.adimlar()}
    assert adlar["A6"].startswith("Tasarım modeli") and adlar["A7"].startswith("Model onayı")


# ---------------------------------------------------------------- Guard provası (kod-tur2 Ö5)


class _Jira:
    def __init__(self) -> None:
        self.olusturulan: list[tuple[str, str, str]] = []
        self.aciklamalar: list[tuple[str, str]] = []

    def story_olustur(self, proje: str, ozet: str, aciklama: str) -> str:
        self.olusturulan.append((proje, ozet, aciklama))
        return "TPD-99"

    def aciklama_yaz(self, anahtar: str, aciklama: str) -> None:
        self.aciklamalar.append((anahtar, aciklama))


def _guard_api(detay):
    return Api(
        {
            "/requirements": [{"id": "g1", "jira_key": "TPD-99"}],
            "/requirements/g1": {"id": "g1", **detay},
        },
        {"/requirements/sync": {"sonuc": {}}, "/requirements/g1/review": {}},
    )


def test_guard_provasi_engel_ve_duzeltme(baglam):
    jira = _Jira()
    engel = {
        "durum": "failed",
        "guard": {
            "durum": "durdu",
            "check_id": "SIM-1a2b3c4d",
            "sonraki_adim": {"etiket": "İçeriği gözden geçir", "rol": "analyst"},
        },
    }
    b = baglam()
    b.api = _guard_api(engel)
    b.jira = jira
    steps.guard_engel(b)
    assert jira.olusturulan and "yok say" in jira.olusturulan[0][2]
    assert all(k.sonuc == PASS for k in b.kontroller)
    assert ("analist", "/requirements/g1/review", None) in b.api.postlar

    b2 = baglam()
    b2.veri["guard_story"] = "TPD-99"
    b2.api = _guard_api({"durum": "findings_open", "guard": {"durum": "temiz"}})
    b2.jira = jira
    steps.guard_duzelt(b2)
    assert jira.aciklamalar == [("TPD-99", steps.GUARD_DUZELTILMIS)]
    assert "yok say" not in steps.GUARD_DUZELTILMIS


def test_guard_provasi_rozet_temizse_basarisiz(baglam):
    b = baglam()
    b.api = _guard_api({"durum": "failed", "guard": {"durum": "temiz"}})
    b.jira = _Jira()
    with pytest.raises(Basarisiz):
        steps.guard_engel(b)


def test_guard_adimlari_yalniz_istenince_ve_z1_oncesi():
    nolar = [a.no for a in steps.adimlar()]
    assert "G1" not in nolar
    nolar = [a.no for a in steps.adimlar(guard_provasi=True)]
    assert nolar.index("G1") < nolar.index("G2") < nolar.index("Z1")
