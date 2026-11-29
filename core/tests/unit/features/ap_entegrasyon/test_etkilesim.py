"""Asistan etkileşim kaydı: outbox referansı, kurucu (maskeli, şemaya uygun), silme olayı."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import jsonschema
import pytest
from sqlalchemy import Engine, text

import tp_core.vendor.ap_contracts as apc
from tp_core.features.assistant import etkilesim
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe.guard import depo, gonderim
from tp_core.proje import proje_icinde, proje_kaydet
from tp_core.vendor.ap_contracts import to_wire

PID = "abcdef012345"
SEMA = json.loads((Path(apc.__file__).parent / "contracts" / "ap-eval-v1.schema.json").read_text())


@pytest.fixture
def hex_proje(engine: Engine):
    with engine.begin() as c:
        proje_kaydet(c, PID, kod="HEX", ad="Hex", kaynak="env")
    k.kaynak_ayarla(
        k.SabitApKurulumKaynagi(
            {
                PID: k.ApKurulum(
                    pid=PID,
                    state="shadow",
                    onay=True,
                    ap_url="https://ap.test",
                    org_id="0123456789ab",
                    tp_assistant_bagli=True,
                )
            }
        )
    )
    with proje_icinde(PID, kaynak="test"):
        yield PID
    k.kaynak_ayarla(None)


def _mesaj(engine: Engine, user, *, icerik: str, cevap_metni: str, tetik: str = "kullanici"):
    sid, mid = uuid.uuid4(), uuid.uuid4()
    cevap = {
        "cevap_bloklari": [{"tur": "paragraf", "metin": cevap_metni, "maddeler": []}],
        "model": "claude-haiku-5-5",
    }
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO asistan_sohbet (id, project_id, kullanici_id) VALUES (:s, :p, :u)"),
            {"s": sid, "p": PID, "u": user.id},
        )
        c.execute(
            text(
                "INSERT INTO asistan_mesaj (id, project_id, sohbet_id, kullanici_id, sira, rol, "
                "icerik, cevap, durum, kaynak, amac, tetik, baglam) VALUES (:m, :p, :s, :u, 2, "
                "'assistant', :i, CAST(:c AS jsonb), 'done', 'model', 'assistant', :t, "
                "CAST(:b AS jsonb))"
            ),
            {
                "m": mid,
                "p": PID,
                "s": sid,
                "u": user.id,
                "i": icerik,
                "c": json.dumps(cevap),
                "t": tetik,
                "b": json.dumps({"rota_kalibi": "/gereksinimler/:id", "ekran": "detay"}),
            },
        )
        c.execute(
            text(
                "INSERT INTO asistan_denetim (project_id, mesaj_id, yon, puan, kategoriler, "
                "karar, kaynak, talep_no, ap_check_id) VALUES (:p, :m, 'soru', 96, '[\"temiz\"]',"
                " 'gec', 'tp-gecit', 'APG-2026-1', 'APG-01JF8Q0000000000000000ABCD'), "
                "(:p, :m, 'cevap', 88, '[\"temiz\"]', 'gec', 'tp-gecit', 'APG-2026-2', NULL)"
            ),
            {"p": PID, "m": mid},
        )
    return sid, mid


def test_outbox_referans_ve_kurucu(engine: Engine, hex_proje, make_user) -> None:
    u = make_user("analyst")
    _, mid = _mesaj(
        engine,
        u,
        icerik="ali@ornek.com hesabı neden kilitli?",
        cevap_metni="Kullanıcı ali@ornek.com için kilit 3 hatalı denemeden.",
    )
    with engine.begin() as c:
        etkilesim.outbox_yaz(c, mid)
    with engine.connect() as c:
        bekleyen = depo.bekleyenler(c, PID)
        assert [(o.tur, o.kaynak_tablo, o.kaynak_id) for o in bekleyen] == [
            ("interaction", "asistan_mesaj", mid)
        ]
        kurucu = gonderim.kurucu("interaction")
        kayit = kurucu(c, bekleyen[0])
    assert "ali@ornek.com" not in kayit.input and "<<PII_EMAIL_1>>" in kayit.input
    assert "ali@ornek.com" not in kayit.output and "<<PII_EMAIL_1>>" in kayit.output
    assert kayit.ai_system_id == "tp-assistant" and kayit.system == "tp.assistant"
    assert kayit.kaynak == "canli" and not kayit.synthetic and kayit.role == "analyst"
    assert kayit.actor.startswith("anon:") and str(u.id) not in kayit.actor
    assert kayit.tp_decision.genel.puan == 88 and kayit.tp_decision.genel.karar == "gec"
    assert kayit.check_ids == ["APG-01JF8Q0000000000000000ABCD"]
    tel = to_wire(kayit)
    jsonschema.validate(tel, {"$ref": "#/$defs/InteractionRecord", "$defs": SEMA["$defs"]})


def test_ap_kapaliyken_outbox_yok(engine: Engine, hex_proje, make_user) -> None:
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({}))
    _, mid = _mesaj(engine, make_user(), icerik="s", cevap_metni="c")
    with engine.begin() as c:
        assert etkilesim.outbox_yaz(c, mid) is None
    with engine.connect() as c:
        assert depo.bekleyenler(c, PID) == []


def test_silinmis_ya_da_ap_mesaji_gonderilmez(engine: Engine, hex_proje, make_user) -> None:
    u = make_user()
    sid, mid = _mesaj(engine, u, icerik="s", cevap_metni="c")
    _, ap_mid = _mesaj(engine, u, icerik="s", cevap_metni="c", tetik="ap")
    with engine.begin() as c:
        c.execute(text("UPDATE asistan_sohbet SET silindi = true WHERE id = :s"), {"s": sid})
    with engine.connect() as c:
        assert etkilesim.etkilesim_kaydi(c, mid) is None
        assert etkilesim.etkilesim_kaydi(c, ap_mid) is None
        assert etkilesim.etkilesim_kaydi(c, uuid.uuid4()) is None


def test_silme_olayi_bir_kez(engine: Engine, hex_proje, make_user) -> None:
    sid, mid = _mesaj(engine, make_user(), icerik="s", cevap_metni="c")
    with engine.begin() as c:
        etkilesim.outbox_yaz(c, mid)
        assert etkilesim.silme_yaz(c, sohbet_id=sid) == 1
        assert etkilesim.silme_yaz(c, sohbet_id=sid) == 0
    with engine.connect() as c:
        silme = [o for o in depo.bekleyenler(c, PID) if o.tur == "silme"]
        olay = gonderim.kurucu("silme")(c, silme[0])
    assert olay.interaction_id == str(mid)


def test_skor_aynen_gosterilir(engine: Engine, hex_proje, monkeypatch) -> None:
    import httpx

    from tp_core.integrations.agent_probe.guard import istemci

    istemci.istemci_ayarla(
        istemci.HttpAgentProbe(
            token=lambda a: "t",
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200,
                    json={
                        "interaction_id": "x" * 10,
                        "status": "scored",
                        "overall": 72,
                        "decision": "pass",
                    },
                )
            ),
        )
    )
    etkilesim.skor_onbellegini_temizle()
    try:
        mid = uuid.uuid4()
        assert etkilesim.etkilesim_skoru(mid) == {"durum": "scored", "overall": 72, "karar": "pass"}
        assert etkilesim.etkilesim_skoru(mid, ag=False)["overall"] == 72
    finally:
        istemci.istemci_ayarla(None)
        etkilesim.skor_onbellegini_temizle()
