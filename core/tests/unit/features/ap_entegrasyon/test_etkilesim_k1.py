"""Kod review tur 1: etkileşim sürümü/rolü cevap anında (Ö10), skor ayrıntıda senkron değil (Ö11),
silme göndericisinin hata sınıfları ve `skipped_legacy` (E2/E3)."""

from __future__ import annotations

import threading
import time
import uuid

import httpx
import pytest
from sqlalchemy import Engine, text

from tests.unit.features.ap_entegrasyon.test_etkilesim import PID, _mesaj, _silme_istemcisi
from tests.unit.features.ap_entegrasyon.test_etkilesim import hex_proje as hex_proje
from tp_core.features.assistant import etkilesim
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe.guard import gonderim
from tp_core.integrations.agent_probe.guard import istemci as ist


@pytest.fixture
def temiz():
    etkilesim.skor_onbellegini_temizle()
    yield
    ist.istemci_ayarla(None)
    etkilesim.skor_onbellegini_temizle()


def _skor_istemcisi(handler) -> None:
    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(handler), devre_acildi=lambda p: None
        )
    )


SKOR = {"interaction_id": "x" * 10, "status": "scored", "overall": 81, "decision": "pass"}


# ------------------------------------------------------------------ Ö11


def test_ayrinti_skoru_beklemez_arka_planda_yeniler(hex_proje, temiz) -> None:
    serbest = threading.Event()
    gorulen: dict[str, float] = {}

    def h(req: httpx.Request) -> httpx.Response:
        gorulen["t"] = req.extensions["timeout"]["read"]
        serbest.wait(2)
        return httpx.Response(200, json=SKOR)

    _skor_istemcisi(h)
    mid = uuid.uuid4()
    bas = time.monotonic()
    assert etkilesim.etkilesim_skoru(mid, arka_plan=True) is None
    assert time.monotonic() - bas < 0.5  # AP yanıtı beklenmedi
    serbest.set()
    for _ in range(50):
        if etkilesim.etkilesim_skoru(mid, ag=False):
            break
        time.sleep(0.05)
    assert etkilesim.etkilesim_skoru(mid, ag=False)["overall"] == 81
    assert gorulen["t"] == pytest.approx(etkilesim.SKOR_ZAMAN_ASIMI_S)


def test_gonderilmedi_404_kisa_ttl(hex_proje, temiz) -> None:
    cagri = {"n": 0}

    def h(req: httpx.Request) -> httpx.Response:
        cagri["n"] += 1
        if cagri["n"] == 1:
            return httpx.Response(404, json={"error": "not_found"})
        return httpx.Response(200, json=SKOR)

    _skor_istemcisi(h)
    zaman = {"t": 1000.0}
    mid = uuid.uuid4()
    assert etkilesim.etkilesim_skoru(mid, saat=lambda: zaman["t"]) is None
    zaman["t"] += etkilesim.SKOR_BOS_TTL_S / 2
    assert etkilesim.etkilesim_skoru(mid, saat=lambda: zaman["t"]) is None  # önbellekten
    assert cagri["n"] == 1
    zaman["t"] += etkilesim.SKOR_BOS_TTL_S / 2 + 0.01
    assert etkilesim.etkilesim_skoru(mid, saat=lambda: zaman["t"])["overall"] == 81


# ------------------------------------------------------------------ Ö10


def test_surum_ve_rol_cevap_aninda(
    engine: Engine,
    hex_proje,
    make_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tp_core.features.assistant import surum
    from tp_core.features.assistant.api import _istemci_cevabi

    u = make_user("analyst")
    _, mid = _mesaj(engine, u, icerik="soru", cevap_metni="cevap")
    with engine.begin() as c:
        etkilesim.cevap_izi_yaz(c, mid, rol="tester")
        eski = surum.dagitim_surumu(c).fingerprint
    monkeypatch.setenv("TP_BUILD_LABEL", "yeni-surum-2")  # dağıtım değişti, outbox gecikti
    with engine.connect() as c:
        assert surum.dagitim_surumu(c).fingerprint != eski
        kayit = etkilesim.etkilesim_kaydi(c, mid)
        cevap = c.execute(
            text("SELECT cevap FROM asistan_mesaj WHERE id = :m"), {"m": mid}
        ).scalar_one()
    assert kayit.deployment_version.fingerprint == eski
    assert kayit.role == "tester"
    assert etkilesim.kayitli_rol(cevap) == "tester"
    assert "_ap" not in _istemci_cevabi(cevap)  # iç alan istemciye gitmez


def test_eski_satir_gonderim_anina_duser(engine: Engine, hex_proje, make_user) -> None:
    u = make_user("analyst")
    _, mid = _mesaj(engine, u, icerik="soru", cevap_metni="cevap")
    with engine.connect() as c:
        kayit = etkilesim.etkilesim_kaydi(c, mid)
    assert kayit.deployment_version.fingerprint and kayit.role == "analyst"
    assert etkilesim.kayitli_surum({}) is None and etkilesim.kayitli_rol(None) is None


# ------------------------------------------------------------------ silme göndericisi


@pytest.mark.parametrize(
    ("durum", "kod"), [(409, "conflict"), (413, None), (422, "invalid"), (403, "cross_project")]
)
def test_silme_kalici_4xx_rejected(hex_proje, temiz, durum, kod) -> None:
    ap = k.kurulum(PID)
    olay = etkilesim.SilmeOlayi(project_id=PID, interaction_id=str(uuid.uuid4()))
    _silme_istemcisi(lambda g: httpx.Response(durum, json={"error": kod} if kod else {}))
    ack = gonderim.GONDERICILER["silme"](ap, [olay])
    assert [r.id for r in ack.rejected] == [olay.interaction_id]


def test_silme_404_yukselir_satir_bekler(hex_proje, temiz) -> None:
    ap = k.kurulum(PID)
    olay = etkilesim.SilmeOlayi(project_id=PID, interaction_id=str(uuid.uuid4()))
    _silme_istemcisi(lambda g: httpx.Response(404, json={"error": "not_found"}))
    with pytest.raises(ist.ApUcYok):
        gonderim.GONDERICILER["silme"](ap, [olay])


def test_silme_skipped_legacy_bekleyen(hex_proje, temiz) -> None:
    ap = k.kurulum(PID)
    olaylar = [
        etkilesim.SilmeOlayi(project_id=PID, interaction_id=str(uuid.uuid4())) for _ in range(3)
    ]
    _silme_istemcisi(
        lambda g: httpx.Response(
            200,
            json={
                "deleted": g["interaction_ids"][:1],
                "already_deleted": [],
                "not_found": [],
                "skipped_legacy": 2,
            },
        )
    )
    ack = gonderim.GONDERICILER["silme"](ap, olaylar)
    assert ack.accepted == 1 and ack.skipped_legacy == 2
    assert ack.bekleyen == [o.interaction_id for o in olaylar[1:]]
