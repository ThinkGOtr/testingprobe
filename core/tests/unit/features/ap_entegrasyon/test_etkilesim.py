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


def _mesaj(
    engine: Engine,
    user,
    *,
    icerik: str,
    cevap_metni: str,
    tetik: str = "kullanici",
    ap_check_id: str | None = "APG-01JF8Q0000000000000000ABCD",
):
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
                " 'gec', 'tp-gecit', 'APG-2026-1', :apc), "
                "(:p, :m, 'cevap', 88, '[\"temiz\"]', 'gec', 'tp-gecit', 'APG-2026-2', NULL)"
            ),
            {"p": PID, "m": mid, "apc": ap_check_id},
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


def _gonderildi(engine: Engine, mid: uuid.UUID, sonuc: str) -> None:
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc) SELECT o.project_id, "
                "o.id, :s FROM guard_outbox o WHERE o.project_id = :p AND o.kaynak_id = :m"
            ),
            {"p": PID, "m": mid, "s": sonuc},
        )


def test_teslim_edilmeyen_etkilesim_durumu(
    engine: Engine, hex_proje, make_user, monkeypatch
) -> None:
    """Canlı duman 4 E-2: kanal gözlemde ama etkileşim AP'ye ulaşmadıysa `skor_yok_durumu` None
    değil; bekliyor → gönderilemedi (süre/sim/red); teslimde None (skor AP'den okunur)."""
    monkeypatch.delenv("TP_AGENT_PROBE", raising=False)
    u = make_user()
    _, mid = _mesaj(engine, u, icerik="s", cevap_metni="c")
    _, yok_mid = _mesaj(engine, u, icerik="s2", cevap_metni="c2")
    with engine.begin() as c:
        etkilesim.outbox_yaz(c, mid)

    def durum(m: uuid.UUID) -> str | None:
        with engine.connect() as c:
            return etkilesim.skor_yok_durumu(conn=c, mesaj_id=m)

    assert etkilesim.skor_yok_durumu() is None  # mesajsız çağrı: eski davranış
    assert durum(yok_mid) is None  # outbox satırı yok (ör. AP öncesi mesaj)
    assert durum(mid) == "ap_gonderim_bekliyor"
    from sqlalchemy.orm import Session

    from tp_core.features.assistant import api as asistan_api
    from tp_core.models.asistan import AsistanMesaj

    with Session(engine) as s:  # mesaj ucu yolu (savepoint içinde okunur)
        assert asistan_api._etkilesim_skoru(s.get(AsistanMesaj, mid), ag=False, session=s) == {
            "durum": "ap_gonderim_bekliyor",
            "overall": None,
            "karar": None,
        }
    monkeypatch.setenv("TP_AGENT_PROBE", "sim")  # köprü açıkça sim: hiç gönderilmeyecek
    assert durum(mid) == "ap_gonderilemedi"
    monkeypatch.setenv("TP_AGENT_PROBE", "")
    # outbox salt eklenir (tp_app UPDATE yetkisi yok): eşik geriye çekilerek süre aşımı kurulur
    monkeypatch.setattr(etkilesim, "GONDERIM_GECIKME_S", -1)
    assert durum(mid) == "ap_gonderilemedi"  # süre aşıldı
    _gonderildi(engine, mid, "accepted")
    assert durum(mid) is None  # AP kabul etti: skor AP'den
    _, red_mid = _mesaj(engine, u, icerik="s3", cevap_metni="c3")
    with engine.begin() as c:
        etkilesim.outbox_yaz(c, red_mid)
    _gonderildi(engine, red_mid, "expired")
    assert durum(red_mid) == "ap_gonderilemedi"


def _ayrik_gorunum() -> k.ApKurulum:
    return k.ApKurulum(
        pid=PID,
        state="enforce",
        onay=True,
        ap_url="https://ap.test",
        org_id="0123456789ab",
        tp_assistant_bagli=False,
        tp_assistant_ayrik=True,
    )


def test_ap_baglantisi_kapaliyken_icerik_gitmez(engine: Engine, hex_proje, make_user) -> None:
    """AP owner "AP'ye bağlı"yı kapattı (Home tp-assistant `linked: false`): kanal off, outbox'a
    referans yazılmaz, kuyrukta önceden kalan satırın kurucusu içerik üretmez (skipped)."""
    _, mid = _mesaj(engine, make_user(), icerik="s", cevap_metni="c")
    with engine.begin() as c:
        assert etkilesim.outbox_yaz(c, mid) is not None  # bağlıyken kuyruğa girdi
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: _ayrik_gorunum()}))
    _, mid2 = _mesaj(engine, make_user(), icerik="s2", cevap_metni="c2")
    with engine.begin() as c:
        assert etkilesim.outbox_yaz(c, mid2) is None
    with engine.connect() as c:
        bekleyen = depo.bekleyenler(c, PID)
        assert [o.kaynak_id for o in bekleyen] == [mid]
        assert gonderim.kurucu("interaction")(c, bekleyen[0]) is None


def test_ap_baglantisi_kapaliyken_koruma_cagrisi_yok(hex_proje) -> None:
    from tp_core.features.assistant import ap_denetim

    k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: _ayrik_gorunum()}))
    assert ap_denetim.kanal_modu(PID) == "off"
    assert ap_denetim.baslat("gizli soru", "soru", uuid.uuid4()) is None


def test_asenkron_t2_bulgusu_mesaja_eslenir(engine: Engine, hex_proje, make_user) -> None:
    """Asenkron T2 (canlı duman): `finding.created` → `guard_bulgu`; mesajın `ap_check_id`'si ya da
    `korelasyon.interaction_id` ile eşlenir. `allow` ve başka sistem bulguları gösterilmez."""
    from tp_core.features.assistant import ap_denetim

    u = make_user()
    _, mid = _mesaj(engine, u, icerik="s", cevap_metni="c")
    _, mid2 = _mesaj(engine, u, icerik="s2", cevap_metni="c2", ap_check_id=None)
    with engine.begin() as c:
        ortak = {"mode": "shadow", "kaynak": "ap", "severity": "high"}
        depo.bulgu_yaz(
            c,
            PID,
            system="tp.assistant",
            channel="input",
            decision="block",
            bulgu="prompt_injection",
            check_id="APG-01JF8Q0000000000000000ABCD",
            feed_seq="1",
            **ortak,
        )
        depo.bulgu_yaz(
            c,
            PID,
            system="tp.assistant",
            channel="output",
            decision="warn",
            bulgu="pii_leak",
            check_id="APG-01JF8Q0000000000000000ZZZZ",
            korelasyon={"interaction_id": str(mid2)},
            feed_seq="2",
            **ortak,
        )
        depo.bulgu_yaz(
            c,
            PID,
            system="tp.assistant",
            channel="input",
            decision="allow",
            bulgu="temiz",
            check_id="APG-01JF8Q0000000000000000ABCD",
            feed_seq="3",
            **ortak,
        )
        depo.bulgu_yaz(
            c,
            PID,
            system="tp.requirement_review",
            channel="input",
            decision="block",
            bulgu="x",
            check_id="APG-01JF8Q0000000000000000ABCD",
            feed_seq="4",
            **ortak,
        )
    with engine.connect() as c:
        b = ap_denetim.ap_bulgulari(c, [mid, mid2, uuid.uuid4()])
    assert set(b) == {mid, mid2}
    assert [(x["yon"], x["karar"], x["bulgu"]) for x in b[mid]] == [
        ("soru", "block", "prompt_injection")
    ]
    assert b[mid][0]["check_id"] == "APG-01JF8Q0000000000000000ABCD"
    assert [(x["yon"], x["karar"], x["mod"]) for x in b[mid2]] == [("cevap", "warn", "shadow")]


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


def _ek_cevap(engine: Engine, sid: uuid.UUID, user, sira: int) -> uuid.UUID:
    mid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO asistan_mesaj (id, project_id, sohbet_id, kullanici_id, sira, rol, "
                "icerik, cevap, durum, kaynak, amac, tetik) VALUES (:m, :p, :s, :u, :n, "
                "'assistant', 's', CAST(:c AS jsonb), 'done', 'model', 'assistant', 'kullanici')"
            ),
            {"m": mid, "p": PID, "s": sid, "u": user.id, "n": sira, "c": json.dumps({})},
        )
    return mid


def test_liste_ucu_etkilesim_skoru(engine: Engine, hex_proje, make_user, monkeypatch) -> None:
    """Canlı duman 4 E-5: sohbet listesi ucu (portal cevap bitince ve Geçmiş'ten açarken bununla
    yükler) her bitmiş asistan cevabına `etkilesim_skoru` koyar; skor yoksa nedeni. AP'ye senkron
    istek yok (yalnız önbellek; son cevaplar için arka planda yenileme), teslim durumu tek sorgu."""
    import time

    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from tp_core.features.assistant import api as asistan_api

    monkeypatch.delenv("TP_AGENT_PROBE", raising=False)
    u = make_user()
    sid, skorlu = _mesaj(engine, u, icerik="s", cevap_metni="c")
    bekleyen = _ek_cevap(engine, sid, u, 4)
    okunuyor = _ek_cevap(engine, sid, u, 6)
    alinamadi = _ek_cevap(engine, sid, u, 8)
    with engine.begin() as c:
        etkilesim.outbox_yaz(c, skorlu)
        etkilesim.outbox_yaz(c, bekleyen)
    _gonderildi(engine, skorlu, "accepted")
    etkilesim.skor_onbellegini_temizle()
    simdi = time.monotonic()
    etkilesim._SKOR_ONBELLEK[(PID, str(skorlu))] = (
        simdi,
        {"durum": "scored", "overall": 72, "karar": "pass"},
    )
    etkilesim._SKOR_ONBELLEK[(PID, str(alinamadi))] = (simdi, None)
    yenilenen: list[str] = []
    monkeypatch.setattr(etkilesim, "_arka_planda_yenile", lambda p, i, saat: yenilenen.append(i))
    monkeypatch.setattr(
        etkilesim, "_skor_cek", lambda *a: pytest.fail("liste ucu AP'ye senkron istek atmamalı")
    )
    sorgular: list[str] = []

    def say(conn, cursor, statement, *a) -> None:
        sorgular.append(statement)

    event.listen(engine, "before_cursor_execute", say)
    try:
        with Session(engine) as s:
            liste = asistan_api.mesajlar(sid, s, u)
    finally:
        event.remove(engine, "before_cursor_execute", say)
        etkilesim.skor_onbellegini_temizle()
    skor = {m["id"]: m.get("etkilesim_skoru") for m in liste}
    assert skor[str(skorlu)] == {"durum": "scored", "overall": 72, "karar": "pass"}
    assert skor[str(bekleyen)]["durum"] == "ap_gonderim_bekliyor"
    assert skor[str(okunuyor)]["durum"] == "ap_skor_okunuyor"
    assert skor[str(alinamadi)]["durum"] == "ap_skor_alinamadi"
    assert yenilenen == [str(okunuyor)]  # yalnız önbellekte olmayan (taze olanlar yenilenmez)
    assert sum("guard_outbox" in q for q in sorgular) == 1  # N+1 yok


def test_liste_ucu_ap_yokken_skor_satiri_yok(engine: Engine, hex_proje, make_user) -> None:
    """AP projeye hiç eklenmemişse skor kavramı yok: alan None (portal satır çizmez)."""
    from sqlalchemy.orm import Session

    from tp_core.features.assistant import api as asistan_api

    k.kaynak_ayarla(k.SabitApKurulumKaynagi({}))
    u = make_user()
    sid, mid = _mesaj(engine, u, icerik="s", cevap_metni="c")
    with Session(engine) as s:
        liste = asistan_api.mesajlar(sid, s, u)
    assert [m.get("etkilesim_skoru") for m in liste if m["id"] == str(mid)] == [None]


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


def _silme_istemcisi(yanit):
    import httpx

    from tp_core.integrations.agent_probe.guard import istemci

    istekler: list[dict] = []

    def h(r: httpx.Request) -> httpx.Response:
        govde = json.loads(r.content)
        istekler.append({"yol": r.url.path, "govde": govde, "pid": r.headers["x-aiprobe-project"]})
        return yanit(govde)

    istemci.istemci_ayarla(
        istemci.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(h), devre_acildi=lambda p: None
        )
    )
    return istekler


def test_silme_outbox_ap_delete_content_ucuna_gider(engine: Engine, hex_proje, make_user) -> None:
    """ap-eval-v1 1.1: sohbet silme ve saklama temizliği olayları `POST
    /v1/interactions:delete-content`'e nedene göre gider; sonuç `accepted` (idempotent)."""
    import httpx

    from tp_core.features.ap_guard import mirror
    from tp_core.integrations.agent_probe.guard import istemci

    user = make_user()
    sid, mid = _mesaj(engine, user, icerik="s", cevap_metni="c")
    _sid2, mid2 = _mesaj(engine, user, icerik="s2", cevap_metni="c2")
    with engine.begin() as c:
        etkilesim.outbox_yaz(c, mid)
        etkilesim.outbox_yaz(c, mid2)
        # interaction satırları zaten gönderilmiş sayılır (yalnız silmeyi sınarız).
        for o in depo.bekleyenler(c, PID):
            depo.gonderildi_yaz(c, PID, [(o.id, "accepted", None)])
        assert etkilesim.silme_yaz(c, sohbet_id=sid) == 1
        c.execute(text("DELETE FROM asistan_mesaj WHERE id = :m"), {"m": mid2})
        assert etkilesim.silme_yaz(c) == 1  # saklama temizliği
    istekler = _silme_istemcisi(
        lambda g: httpx.Response(
            200,
            json={
                "deleted": g["interaction_ids"][:1],
                "already_deleted": [],
                "not_found": g["interaction_ids"][1:],
                "skipped_legacy": 0,
            },
        )
    )
    try:
        sonuc = mirror.TurSonucu(kip="http")
        mirror.outbox_bosalt(engine, k.kurulum(PID), sonuc)
    finally:
        istemci.istemci_ayarla(None)
    assert {i["yol"] for i in istekler} == {"/v1/interactions:delete-content"}
    nedenler = {i["govde"]["reason"]: i["govde"]["interaction_ids"] for i in istekler}
    assert nedenler == {"tp_conversation_deleted": [str(mid)], "tp_retention_expired": [str(mid2)]}
    assert all(i["govde"]["schema_version"] == "1.1" and i["pid"] == PID for i in istekler)
    assert all("tp_ref" not in i["govde"] for i in istekler)
    assert sonuc.gonderilen == 2 and sonuc.atlanan == 0 and sonuc.hata is None
    with engine.connect() as c:
        sonuclar = (
            c.execute(
                text(
                    "SELECT g.sonuc FROM guard_gonderildi g "
                    "JOIN guard_outbox o ON o.id = g.outbox_id "
                    "WHERE o.tur = 'silme'"
                )
            )
            .scalars()
            .all()
        )
    assert sorted(sonuclar) == ["accepted", "accepted"]


def test_silme_400_reddedilir_401_turu_durdurur(engine: Engine, hex_proje, make_user) -> None:
    import httpx

    from tp_core.integrations.agent_probe.guard import istemci

    ap = k.kurulum(PID)
    olay = etkilesim.SilmeOlayi(project_id=PID, interaction_id=str(uuid.uuid4()))
    _silme_istemcisi(lambda g: httpx.Response(400, json={"error": "invalid_request"}))
    try:
        ack = gonderim.GONDERICILER["silme"](ap, [olay])
        assert [r.id for r in ack.rejected] == [olay.interaction_id]
        _silme_istemcisi(lambda g: httpx.Response(401, json={"error": "invalid_caller"}))
        with pytest.raises(istemci.ApYapilandirmaHatasi):
            gonderim.GONDERICILER["silme"](ap, [olay])
    finally:
        istemci.istemci_ayarla(None)


def test_silme_istegi_tam_olarak_bir_hedef() -> None:
    from tp_core.vendor.ap_contracts.evaluation import InteractionContentDeleteRequest, TpRef

    with pytest.raises(ValueError):
        InteractionContentDeleteRequest(project_id=PID)
    with pytest.raises(ValueError):
        InteractionContentDeleteRequest(
            project_id=PID, interaction_ids=["a" * 10], tp_ref=TpRef(session_id="s1")
        )
    assert InteractionContentDeleteRequest(project_id=PID, tp_ref=TpRef(session_id="s1")).tp_ref
