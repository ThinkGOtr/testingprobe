"""AP entegrasyonu temeli (Şerit T): 0053/0054 yetkileri, kuyruk ertelemesi (fail-defer),
kayıtçının outbox referansı, `guard_*` deposu."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from sqlalchemy import Engine, text

from tp_core.audit import PgCallRecorder
from tp_core.gateway.errors import GuardEngeli, GuardErtele
from tp_core.integrations.agent_probe.guard import depo
from tp_core.ports import GuardDecision, GuardFinding
from tp_core.proje import mevcut_pid
from tp_core.workflow.jobs import HandlerSpec, JobContext, enqueue, job_handler, process_one

from .conftest import Db

GUARD_TABLOLARI = (
    "guard_karar",
    "guard_istisna",
    "guard_bulgu",
    "guard_outbox",
    "guard_gonderildi",
    "guard_feed_imlec",
    "guard_pii_desen",  # 0060
)


@pytest.fixture(autouse=True)
def _proje_baglami(proje: object) -> None:
    """Testler `test-a` bağlamında."""


def _app(db: Db) -> psycopg.Connection:
    return psycopg.connect(db.app_url.replace("+psycopg", ""), autocommit=True)


@pytest.mark.parametrize("tablo", GUARD_TABLOLARI)
@pytest.mark.parametrize("islem", ["UPDATE {t} SET id = id", "DELETE FROM {t}"])
def test_guard_tablolari_append_only(db: Db, tablo: str, islem: str) -> None:
    with _app(db) as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute(islem.format(t=tablo))


def test_ap_asistan_isi_tekil_ve_guncellenebilir(engine: Engine) -> None:
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ap_asistan_isi (project_id, run_id, case_id, purpose, initiated_by) "
                "VALUES (:p, 'APR-1', 'c1', 'try', 'u1')"
            ),
            {"p": mevcut_pid()},
        )
        c.execute(text("UPDATE ap_asistan_isi SET durum = 'running'"))
    with pytest.raises(Exception, match="ap_asistan_isi_idem_uq"), engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ap_asistan_isi (project_id, run_id, case_id, purpose, initiated_by) "
                "VALUES (:p, 'APR-1', 'c1', 'try', 'u1')"
            ),
            {"p": mevcut_pid()},
        )


def _kayit(**fns) -> dict[str, HandlerSpec]:
    reg: dict[str, HandlerSpec] = {}
    for tur, (fn, kw) in fns.items():
        job_handler(tur, registry=reg, **kw)(fn)
    return reg


def test_ertele_denemeyi_artirmaz_ve_sayaci_tutar(engine: Engine) -> None:
    gorulen: list[JobContext] = []

    def bekle(ctx: JobContext) -> None:
        gorulen.append(ctx)
        raise GuardErtele(60)

    reg = _kayit(g=(bekle, {"max_deneme": 1}))
    with engine.begin() as c:
        jid = enqueue(c, "g", {"requirement_id": "r"})
    s = process_one(engine, "w", reg)
    assert s is not None and s.durum == "ertele"
    with engine.connect() as c:
        row = c.execute(text("SELECT * FROM job WHERE id = :i"), {"i": jid}).one()
        bekleme = c.execute(
            text("SELECT extract(epoch FROM run_after - now()) FROM job WHERE id = :i"),
            {"i": jid},
        ).scalar_one()
    assert row.durum == "retry" and row.deneme == 0
    assert row.yuk["guard_ertele"]["sayac"] == 1 and row.yuk["guard_ertele"]["ilk"]
    assert row.yuk["requirement_id"] == "r"
    assert 50 < bekleme <= 60
    with engine.begin() as c:
        c.execute(text("UPDATE job SET run_after = now() WHERE id = :i"), {"i": jid})
    process_one(engine, "w", reg)  # max_deneme=1 olsa da ertelenir (deneme artmadı)
    with engine.connect() as c:
        row2 = c.execute(text("SELECT * FROM job WHERE id = :i"), {"i": jid}).one()
    assert row2.durum == "retry" and row2.yuk["guard_ertele"]["sayac"] == 2
    assert row2.yuk["guard_ertele"]["ilk"] == row.yuk["guard_ertele"]["ilk"]
    assert gorulen[1].yuk["guard_ertele"]["sayac"] == 1


def test_guard_engeli_kalici_hata(engine: Engine) -> None:
    def engel(_ctx: JobContext) -> None:
        raise GuardEngeli("AP engelledi: APG-01JF8Q")

    reg = _kayit(e=(engel, {"max_deneme": 3}))
    with engine.begin() as c:
        jid = enqueue(c, "e")
    assert process_one(engine, "w", reg).durum == "failed"
    with engine.connect() as c:
        row = c.execute(text("SELECT durum, son_hata FROM job WHERE id = :i"), {"i": jid}).one()
    assert row.son_hata == "AP engelledi: APG-01JF8Q"


def test_kayitci_guard_mirror_isaretinde_outbox_referansi_yazar(engine: Engine) -> None:
    rec = PgCallRecorder(engine)
    rid = rec.record_ai_call(
        {
            "amac": "case_review",
            "saglayici": "fake",
            "model": "m",
            "mod": "live",
            "ek": {"guard_mirror": {"system": "tp.case_review", "channel": "output"}},
        }
    )
    rec.record_ai_call({"amac": "case_review", "saglayici": "fake", "model": "m", "mod": "live"})
    with engine.connect() as c:
        bekleyen = depo.bekleyenler(c, mevcut_pid())
    assert len(bekleyen) == 1
    o = bekleyen[0]
    assert (o.kaynak_tablo, o.kaynak_id, o.system, o.channel) == (
        "ai_call",
        rid,
        "tp.case_review",
        "output",
    )
    with engine.begin() as c:
        depo.gonderildi_yaz(c, mevcut_pid(), [(o.id, "accepted", None)])
        depo.gonderildi_yaz(c, mevcut_pid(), [(o.id, "accepted", None)])  # idempotent
    with engine.connect() as c:
        assert depo.bekleyenler(c, mevcut_pid()) == []


def test_karar_istisna_bulgu_imlec(engine: Engine) -> None:
    pid, rid = mevcut_pid(), uuid.uuid4()
    karar = GuardDecision(
        decision="block",
        kaynak="ap",
        mode="enforce",
        check_id="APG-01JF8Q0000000000000000ABCD",
        policy_version="p-2",
        findings=[
            GuardFinding(check="prompt_injection", severity="high", segment="d", span=(1, 5))
        ],
    )
    with engine.begin() as c:
        depo.karar_yaz(
            c,
            pid,
            requirement_id=rid,
            kaynak_hash="h1",
            system="tp.requirement_review",
            karar=None,
            decision="denetlenmedi",
            mode="enforce",
        )
        depo.karar_yaz(
            c,
            pid,
            requirement_id=rid,
            kaynak_hash="h1",
            system="tp.requirement_review",
            karar=karar,
        )
    with engine.connect() as c:
        son = depo.son_karar(c, pid, rid, "h1")
        assert son is not None and son.decision == "block" and son.kisa_no == "0000ABCD"
        assert son.bulgular[0]["span"] == [1, 5]
        assert depo.son_karar(c, pid, rid, "h2") is None
        assert depo.kararlar(c, pid, [rid])[rid].check_id == karar.check_id
    simdi = datetime.now(UTC)
    with engine.begin() as c:
        assert depo.istisna_yaz(
            c,
            pid,
            exception_id="APX-1",
            check_id=karar.check_id,
            kaynak_hash="h1",
            olay="granted",
            son_gecerlilik=simdi + timedelta(days=1),
        )
        assert not depo.istisna_yaz(
            c, pid, exception_id="APX-1", check_id=karar.check_id, kaynak_hash="h1", olay="granted"
        )
    with engine.connect() as c:
        assert depo.istisna_gecerli(c, pid, "h1", simdi) == "APX-1"
    with engine.begin() as c:
        depo.istisna_yaz(
            c, pid, exception_id="APX-1", check_id=karar.check_id, kaynak_hash="h1", olay="revoked"
        )
        depo.bulgu_yaz(
            c,
            pid,
            system="tp.case_review",
            channel="output",
            decision="block",
            mode="enforce",
            severity="high",
            bulgu="secret",
            kaynak="ap",
            check_id="APG-X",
            workflow_id=rid,
            feed_seq="s1",
        )
        assert not depo.bulgu_yaz(
            c,
            pid,
            system="tp.case_review",
            channel="output",
            decision="block",
            mode="enforce",
            severity="high",
            bulgu="secret",
            kaynak="ap",
            check_id="APG-X",
            feed_seq="s1",
        )
        depo.imlec_yaz(c, pid, "c1")
        depo.imlec_yaz(c, pid, "c2")
    with engine.connect() as c:
        assert depo.istisna_gecerli(c, pid, "h1", simdi) is None
        assert depo.acik_yuksek_bulgu(c, pid, workflow_id=rid) == "APG-X"
        assert depo.imlec_oku(c, pid) == "c2"
