"""Şerit T-A2: `guard.mirror` (outbox + feed + eskime), telafi, Jira etiketi işleri."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

from tp_core.audit import PgCallRecorder, append_audit
from tp_core.features.ap_guard import isler, jira_etiketi, mirror
from tp_core.features.ap_guard import jobs as ap_jobs
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe.guard import depo
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.proje import proje_icinde, proje_kaydet
from tp_core.workflow import jobs as jobq

P1, P2 = "aaaaaaaaaaa1", "bbbbbbbbbbb2"


def _ap(pid: str, *, mode: dict[str, str] | None = None) -> k.ApKurulum:
    return k.ApKurulum(
        pid=pid,
        state="shadow",
        onay=True,
        ap_url="https://ap.test",
        org_id="0123456789ab",
        modes=mode or {},
    )


@pytest.fixture
def projeler(engine: Engine) -> Iterator[None]:
    with engine.begin() as c:
        for pid in (P1, P2):
            proje_kaydet(c, pid, kod=pid.upper(), ad=pid, kaynak="env")
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({P1: _ap(P1), P2: _ap(P2)}))
    yield
    k.kaynak_ayarla(None)
    ist.istemci_ayarla(None)


class SahteAp:
    def __init__(self) -> None:
        self.istekler: list[tuple[str, str, dict[str, Any] | None, dict[str, str]]] = []
        self.feed: list[dict[str, Any]] = []
        self.durum: int | None = None
        self.feed_imlec = "c1"

    def __call__(self, req: httpx.Request) -> httpx.Response:
        govde = json.loads(req.content) if req.content else None
        self.istekler.append((req.method, req.url.path, govde, dict(req.headers)))
        if self.durum is not None:
            return httpx.Response(self.durum, json={"error": "invalid_caller"})
        if req.url.path == "/v1/guard/events":
            return httpx.Response(200, json={"accepted": len(govde["events"]), "duplicates": 0})
        if req.url.path == "/v1/guard/feed":
            return httpx.Response(
                200, json={"events": self.feed, "next_cursor": self.feed_imlec, "has_more": False}
            )
        if req.url.path == "/v1/guard/check":
            return httpx.Response(
                200,
                json={
                    "check_id": "APG-01JF8Q0000000000000000TAF1",
                    "decision": "allow",
                    "mode": "shadow",
                    "policy_version": "p-1",
                    "detector_bundle": "d-2026.11.3",
                    "tiers_run": ["t0"],
                    "degraded": False,
                },
            )
        return httpx.Response(404, json={"error": "not_found"})

    def yol(self, yol: str) -> list[tuple[str, str, Any, dict[str, str]]]:
        return [i for i in self.istekler if i[1] == yol]


@pytest.fixture
def ap(projeler: None) -> SahteAp:
    s = SahteAp()
    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(s), devre_acildi=lambda pid: None
        )
    )
    return s


def _ai_call(engine: Engine, n: int, amac: str = "case_review") -> list[uuid.UUID]:
    rec = PgCallRecorder(engine)
    return [
        rec.record_ai_call(
            {
                "amac": amac,
                "saglayici": "fake",
                "model": "m",
                "mod": "live",
                "cikti": {"sonuc": f"çıktı {i} ali@ornek.com"},
                "ek": {"guard_mirror": {"system": f"tp.{amac}", "channel": "output"}},
            }
        )
        for i in range(n)
    ]


def _bekleyen(engine: Engine, pid: str) -> int:
    with engine.connect() as c:
        return len(depo.bekleyenler(c, pid, limit=10_000))


def test_iki_projeden_karisik_outbox_proje_basina_ayri_istek(engine: Engine, ap: SahteAp) -> None:
    with proje_icinde(P1):
        _ai_call(engine, 105)
    with proje_icinde(P2):
        _ai_call(engine, 3)
    for pid in (P1, P2):
        with proje_icinde(pid):
            s = mirror.tur(engine, pid, gateway_mode="live")
            assert s.hata is None and s.kip == "http"
    olaylar = ap.yol("/v1/guard/events")
    assert [len(i[2]["events"]) for i in olaylar] == [100, 5, 3]
    for _, _, govde, bas in olaylar:
        assert {e["project_id"] for e in govde["events"]} == {bas["x-aiprobe-project"]}
    # içerik gönderim anında maskelendi (PII gitmez)
    metin = json.dumps(olaylar[0][2], ensure_ascii=False)
    assert "ali@ornek.com" not in metin and "<<PII_EMAIL_1>>" in metin
    assert _bekleyen(engine, P1) == 0 and _bekleyen(engine, P2) == 0


def test_silinmis_kaynak_skipped_kurucusuz_tur_bekler(
    engine: Engine, ap: SahteAp, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tp_core.integrations.agent_probe.guard import gonderim

    # `interaction` kurucusu T-B'de kayıtlı; kurucusuz tür davranışı için gizlenir.
    gercek = gonderim.kurucu
    monkeypatch.setattr(
        gonderim, "kurucu", lambda tur: None if tur == "interaction" else gercek(tur)
    )
    with proje_icinde(P1), engine.begin() as c:
        depo.outbox_ekle(
            c,
            P1,
            tur="guard_event",
            kaynak_tablo="ai_call",
            kaynak_id=uuid.uuid4(),
            system="tp.case_review",
            channel="output",
        )
        depo.outbox_ekle(
            c,
            P1,
            tur="interaction",
            kaynak_tablo="asistan_mesaj",
            kaynak_id=uuid.uuid4(),
            system="tp.assistant",
        )
    with proje_icinde(P1):
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.atlanan == 1 and s.bekleyen_tursuz == 1
    with engine.connect() as c:
        kalan = depo.bekleyenler(c, P1)
        sonuc = c.execute(text("SELECT sonuc FROM guard_gonderildi")).scalars().all()
    assert [o.tur for o in kalan] == ["interaction"] and sonuc == ["skipped"]
    assert ap.yol("/v1/guard/events") == []


def test_tp_kipinde_ag_yok_eskime_uygulanir(engine: Engine, ap: SahteAp) -> None:
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({}))  # AP kapalı → tp
    with proje_icinde(P1):
        _ai_call(engine, 2)
        with engine.begin() as c:
            oid = depo.outbox_ekle(
                c,
                P1,
                tur="guard_event",
                kaynak_tablo="ai_call",
                kaynak_id=uuid.uuid4(),
                system="tp.case_review",
            )
        with engine.begin() as c:  # append-only: eski satır doğrudan eski zamanla eklenir
            c.execute(
                text(
                    "INSERT INTO guard_outbox (project_id, tur, kaynak_tablo, kaynak_id, system, "
                    "olusturma) VALUES (:p, 'guard_event', 'ai_call', :k, 'tp.x', :t)"
                ),
                {"p": P1, "k": uuid.uuid4(), "t": datetime.now(UTC) - timedelta(days=8)},
            )
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.kip == "tp" and s.eskiyen == 1
    assert ap.istekler == []
    assert _bekleyen(engine, P1) == 3 and oid


def test_ust_sinir_en_eskileri_eskitir(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, projeler: None
) -> None:
    monkeypatch.setattr(mirror, "UST_SINIR", 2)
    with proje_icinde(P1), engine.begin() as c:
        ids = [
            depo.outbox_ekle(
                c,
                P1,
                tur="guard_event",
                kaynak_tablo="ai_call",
                kaynak_id=uuid.uuid4(),
                system="tp.x",
            )
            for _ in range(4)
        ]
        assert mirror.eskit(c, P1) == 2
    with engine.connect() as c:
        assert [o.id for o in depo.bekleyenler(c, P1)] == ids[2:]


@pytest.mark.parametrize("durum", [503, 401])
def test_ap_hatasi_turu_dusurmez_satirlar_bekler(engine: Engine, ap: SahteAp, durum: int) -> None:
    with proje_icinde(P1):
        _ai_call(engine, 2)
        ap.durum = durum
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.hata and _bekleyen(engine, P1) == 2
    if durum == 401:
        with engine.connect() as c:
            assert (
                c.execute(
                    text("SELECT count(*) FROM audit_event WHERE eylem = 'agent_probe.guard_dusus'")
                ).scalar_one()
                >= 1
            )


def test_zaman_asimi_turu_dusurmez(engine: Engine, projeler: None) -> None:
    def h(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("t")

    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(h), devre_acildi=lambda pid: None
        )
    )
    with proje_icinde(P1):
        _ai_call(engine, 1)
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.hata == "ApErisilemez" and _bekleyen(engine, P1) == 1


def _karar(
    engine: Engine, pid: str, rid: uuid.UUID, check_id: str | None, decision: str, h: str = "h" * 64
) -> None:
    from tp_core.ports import GuardDecision

    with engine.begin() as c:
        if check_id:
            depo.karar_yaz(
                c,
                pid,
                requirement_id=rid,
                kaynak_hash=h,
                system="tp.requirement_review",
                karar=GuardDecision(
                    decision=decision, kaynak="ap", mode="enforce", check_id=check_id
                ),
            )
        else:
            depo.karar_yaz(
                c,
                pid,
                requirement_id=rid,
                kaynak_hash=h,
                system="tp.requirement_review",
                karar=None,
                decision=decision,
                mode="enforce",
            )


CHECK = "APG-01JF8Q0000000000000000ABCD"


def test_feed_olaylari_tablolara_istisna_idempotent_is(engine: Engine, ap: SahteAp) -> None:
    rid = uuid.uuid4()
    _karar(engine, P1, rid, CHECK, "block")
    ts = datetime.now(UTC).isoformat()
    ap.feed = [
        {
            "seq": "s1",
            "type": "finding.created",
            "ts": ts,
            "project_id": P1,
            "data": {
                "check_id": CHECK,
                "system": "tp.requirement_review",
                "channel": "input",
                "decision": "block",
                "mode": "enforce",
                "finding": {"check": "prompt_injection", "severity": "high"},
            },
        },
        {
            "seq": "s2",
            "type": "exception.granted",
            "ts": ts,
            "project_id": P1,
            "data": {
                "exception_id": "APX-01JF8Q0000000000000000ABCD",
                "check_id": CHECK,
                "kaynak_hash": "h" * 64,
                "veren": "uid:rev1",
                "gerekce": "zararsız alıntı",
                "son_gecerlilik": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
            },
        },
        {
            "seq": "s3",
            "type": "interaction.scored",
            "ts": ts,
            "project_id": P1,
            "data": {"interaction_id": "x"},
        },
        {"seq": "s4", "type": "gelecek.tur", "ts": ts, "project_id": P1, "data": {}},
    ]
    with proje_icinde(P1):
        s1 = mirror.tur(engine, P1, gateway_mode="live")
        s2 = mirror.tur(engine, P1, gateway_mode="live")  # aynı feed tekrar
    assert s1.feed_olay == 3 and s2.hata is None  # şemaya uymayan olay atlandı
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM guard_bulgu")).scalar_one() == 1
        b = c.execute(text("SELECT requirement_id, kaynak FROM guard_bulgu")).one()
        assert b.requirement_id == rid and b.kaynak == "ap"
        assert c.execute(text("SELECT count(*) FROM guard_istisna")).scalar_one() == 1
        isler_ = (
            c.execute(text("SELECT idempotency_key FROM job WHERE tur = 'guard.istisna_inceleme'"))
            .scalars()
            .all()
        )
        assert isler_ == [f"guard-istisna:{'h' * 64}:{CHECK}"]
        assert depo.imlec_oku(c, P1) == "c1"


def test_feed_yabanci_proje_olayi_islenmez(engine: Engine, ap: SahteAp) -> None:
    ap.feed = [
        {
            "seq": "s1",
            "type": "finding.created",
            "ts": datetime.now(UTC).isoformat(),
            "project_id": P2,
            "data": {
                "check_id": CHECK,
                "system": "tp.requirement_review",
                "channel": "input",
                "decision": "block",
                "mode": "enforce",
                "finding": {"check": "prompt_injection", "severity": "high"},
            },
        }
    ]
    with proje_icinde(P1):
        mirror.tur(engine, P1, gateway_mode="live")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM guard_bulgu")).scalar_one() == 0


def _gereksinim(
    engine: Engine,
    pid: str,
    h: str = "h" * 64,
    jira_key: str | None = "TPD-9",
    durum: str = "failed",
) -> uuid.UUID:
    rid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO requirement (id, project_id, kaynak, jira_key, baslik, aciklama, "
                "kaynak_hash, durum) VALUES (:i, :p, 'jira', :j, 'Başlık', 'Açıklama', :h, :d)"
            ),
            {"i": rid, "p": pid, "j": jira_key, "h": h, "d": durum},
        )
    return rid


def test_telafi_adaylari_ve_deneme(
    engine: Engine, ap: SahteAp, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")  # REPLAY'de Guard `sim` (ağ yok)
    with proje_icinde(P1):
        rid = _gereksinim(engine, P1)
        _karar(engine, P1, rid, None, "denetlenmedi")
        with engine.begin() as c:
            assert isler.telafileri_kuyruga(c, P1) == 1
            assert isler.telafileri_kuyruga(c, P1) == 0  # bekleyen telafisi olan atlanır
            n = c.execute(text("SELECT count(*) FROM job WHERE tur = 'guard.telafi'")).scalar_one()
        assert n == 1
        # Ö2: başarısız biten telafi kalıcı değil — 1 saat sonra yeni dalgada yeniden kuyruğa girer
        with engine.begin() as c:
            c.execute(
                text(
                    "UPDATE job SET durum = 'failed', guncelleme = now() - interval '2 hours' "
                    "WHERE tur = 'guard.telafi'"
                )
            )
        monkeypatch.setattr("time.time", lambda: 10_000_000.0)
        with engine.begin() as c:
            assert isler.telafileri_kuyruga(c, P1) == 1
            n = c.execute(text("SELECT count(*) FROM job WHERE tur = 'guard.telafi'")).scalar_one()
        assert n == 2
        monkeypatch.undo()
        monkeypatch.setenv("TP_MODEL_MODE", "live")
        assert jobq.REGISTRY[isler.JOB_TELAFI].max_deneme == 4
        ap.durum = 503
        with pytest.raises(RuntimeError):
            isler.telafi({"requirement_id": str(rid), "kaynak_hash": "h" * 64}, son_deneme=False)
        ap.durum = None
        sonuc = isler.telafi(
            {"requirement_id": str(rid), "kaynak_hash": "h" * 64}, son_deneme=False
        )
        assert sonuc["decision"] == "allow"
        with engine.begin() as c:
            assert isler.telafi_adaylari(c, P1) == []
        # içerik değiştiyse atlanır
        assert (
            isler.telafi({"requirement_id": str(rid), "kaynak_hash": "x" * 64}, son_deneme=False)[
                "durum"
            ]
            == "atlandi"
        )


class SahteJira:
    def __init__(self) -> None:
        self.cagrilar: list[tuple[str, str, Any]] = []

    def add_labels(self, key: str, labels: list[str]) -> None:
        self.cagrilar.append(("ekle", key, list(labels)))

    def remove_labels(self, key: str, labels: list[str]) -> None:
        self.cagrilar.append(("kaldir", key, list(labels)))

    def add_comment(self, key: str, body: str) -> str:
        self.cagrilar.append(("yorum", key, body))
        return "1"


@pytest.fixture
def jira(monkeypatch: pytest.MonkeyPatch) -> SahteJira:
    j = SahteJira()
    monkeypatch.setattr(jira_etiketi, "jira_saglayici", lambda: j)
    return j


def _isle(engine: Engine, pid: str) -> list[Any]:
    out = []
    with proje_icinde(pid):
        for _ in range(10):
            s = jobq.process_one(engine, "w", turler=[jira_etiketi.JOB_JIRA_ETIKET])
            if s is None:
                break
            out.append(s)
    return out


def test_jira_etiketi_yalniz_korumada_idempotent_ve_kaldirma(
    engine: Engine, projeler: None, jira: SahteJira
) -> None:
    with proje_icinde(P1):
        rid = _gereksinim(engine, P1)
        with engine.begin() as c:
            a = jira_etiketi.etiket_kuyruga(c, P1, rid, "h" * 64, CHECK, kaldir=False)
            b = jira_etiketi.etiket_kuyruga(c, P1, rid, "h" * 64, CHECK, kaldir=False)
        assert a == b
    s = _isle(engine, P1)  # gözlem modu: Jira'ya yansımaz
    assert s[0].deger["neden"] == "koruma_modu_degil" and jira.cagrilar == []

    k.kaynak_ayarla(
        k.SabitApKurulumKaynagi({P1: _ap(P1, mode={"tp.requirement_review": "enforce"})})
    )
    with proje_icinde(P1):
        rid2 = _gereksinim(engine, P1, h="2" * 64, jira_key="TPD-10")
        with engine.begin() as c:
            jira_etiketi.etiket_kuyruga(c, P1, rid2, "2" * 64, CHECK, kaldir=True)
    assert _isle(engine, P1)[0].deger["neden"] == "etiket_eklenmemis"
    with proje_icinde(P1), engine.begin() as c:
        jira_etiketi.etiket_kuyruga(
            c, P1, rid2, "2" * 64, "APG-01JF8Q0000000000000000ZZZ1", kaldir=False
        )
    assert _isle(engine, P1)[0].deger["durum"] == "eklendi"
    assert jira.cagrilar[0] == ("ekle", "TPD-10", [jira_etiketi.ETIKET])
    yorum = jira.cagrilar[1][2]
    assert "ZZZ1" in yorum and "prompt" not in yorum and "karakter" not in yorum
    with proje_icinde(P1), engine.begin() as c:
        jira_etiketi.etiket_kuyruga(
            c, P1, rid2, "2" * 64, "APG-01JF8Q0000000000000000ZZZ1", kaldir=True
        )
    assert _isle(engine, P1)[0].deger["durum"] == "kaldirildi"
    assert jira.cagrilar[2] == ("kaldir", "TPD-10", [jira_etiketi.ETIKET])
    assert "Kontrol tamamlandı" in jira.cagrilar[3][2]


def test_jira_hatasi_dort_deneme(
    engine: Engine, projeler: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Bozuk(SahteJira):
        def add_labels(self, key: str, labels: list[str]) -> None:
            raise RuntimeError("jira 500")

    monkeypatch.setattr(jira_etiketi, "jira_saglayici", lambda: Bozuk())
    k.kaynak_ayarla(
        k.SabitApKurulumKaynagi({P1: _ap(P1, mode={"tp.requirement_review": "enforce"})})
    )
    with proje_icinde(P1):
        rid = _gereksinim(engine, P1)
        with engine.begin() as c:
            jid = jira_etiketi.etiket_kuyruga(c, P1, rid, "h" * 64, CHECK, kaldir=False)
    assert jobq.REGISTRY[jira_etiketi.JOB_JIRA_ETIKET].max_deneme == 4
    s = _isle(engine, P1)
    assert s[0].durum == "retry"
    with engine.connect() as c:
        assert (
            c.execute(text("SELECT max_deneme FROM job WHERE id = :i"), {"i": jid}).scalar_one()
            == 4
        )


def test_etiket_icerik_hashine_girmez() -> None:
    """K6 (a): etiket ve TP yorumları içerik hash'ine girmez → yeni denetim döngüsü yok."""
    from tp_core.workflow.service import CONTENT_FIELDS

    assert set(CONTENT_FIELDS["requirement"]) == {"baslik", "aciklama", "kabul_kriterleri"}


def test_mirror_zinciri_tek_bekleyen(engine: Engine, projeler: None) -> None:
    with proje_icinde(P1), engine.begin() as c:
        assert ap_jobs.ensure_mirror(c) is not None
        assert ap_jobs.ensure_mirror(c) is None


def test_devre_acilinca_bildirim(projeler: None) -> None:
    acilan: list[str] = []
    c = ist.HttpAgentProbe(
        token=lambda a: "t",
        transport=httpx.MockTransport(lambda r: httpx.Response(500)),
        devre_acildi=acilan.append,
    )
    from tp_core.vendor.ap_contracts import guard as wire

    istek = wire.GuardCheckRequest(
        system="tp.case_review",
        channel="input",
        segments=[wire.Segment(id="s", trust="untrusted", text="x")],
    )
    for _ in range(3):
        with pytest.raises(ist.ApErisilemez):
            c.check(_ap(P1), istek)
    assert acilan == [P1]


def test_home_bildirimi_hata_yutar(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.integrations.agent_probe.guard import bildirim

    monkeypatch.setenv("TP_AUTH_MODE", "local")
    assert bildirim.gonder(P1, "x") is False
    bildirim.devre_acildi(P1)  # yerel kip: no-op, hata yok


def test_istisna_incelemesi_yeniden_inceleme_baslatir(
    engine: Engine, projeler: None, jira: SahteJira
) -> None:
    with proje_icinde(P1):
        rid = _gereksinim(engine, P1)
        sonuc = isler.istisna_incelemesi(
            {"requirement_id": str(rid), "kaynak_hash": "h" * 64, "check_id": CHECK}
        )
        assert sonuc["durum"] == "basladi"
        degisti = isler.istisna_incelemesi(
            {"requirement_id": str(rid), "kaynak_hash": "x" * 64, "check_id": CHECK}
        )
        assert degisti["neden"] == "icerik_degisti"
    with engine.connect() as c:
        durum = c.execute(
            text("SELECT durum FROM requirement WHERE id = :i"), {"i": rid}
        ).scalar_one()
        kaldir = c.execute(
            text(
                "SELECT count(*) FROM job WHERE tur = 'guard.jira_etiket' "
                "AND (yuk ->> 'kaldir')::boolean"
            )
        ).scalar_one()
    assert durum == "in_review" and kaldir == 1


# ------------------------------------- policy.published (Kurulum Zekâsı ek PII desenleri)

BAYI = r"\bBY-[0-9]{5}\b"


def _politika(
    seq: str,
    pid: str = P1,
    desenler: list[dict[str, Any]] | None = None,
    *,
    olay_pid: str | None = None,
    ozet: str | None = None,
    pv: str = "p-3",
) -> dict[str, Any]:
    from tp_core.integrations.agent_probe.guard.pii_desen import desen_ozeti

    desenler = [{"kind": "BAYI_KODU", "pattern": BAYI}] if desenler is None else desenler
    return {
        "seq": seq,
        "type": "policy.published",
        "ts": datetime.now(UTC).isoformat(),
        "project_id": olay_pid or pid,
        "data": {
            "pid": pid,
            "policy_version": pv,
            "pii_patterns": desenler,
            "pii_patterns_digest": ozet or desen_ozeti(desenler),
            "published_at": datetime.now(UTC).isoformat(),
        },
    }


def _denetimler(engine: Engine, eylem: str) -> list[dict[str, Any]]:
    with engine.connect() as c:
        return list(
            c.execute(
                text("SELECT ozet FROM audit_event WHERE eylem = :e ORDER BY id"), {"e": eylem}
            ).scalars()
        )


def test_feed_politika_yayini_desenleri_yazar_ve_maskeleyiciyi_besler(
    engine: Engine, ap: SahteAp
) -> None:
    from tp_core.integrations.agent_probe.guard.hazirla import (
        ek_desen_onbellegini_temizle,
        ek_desenler,
    )

    ek_desen_onbellegini_temizle()
    assert ek_desenler(P1) == ()  # önbelleğe boş küme girer
    ap.feed = [
        _politika(
            "s1",
            desenler=[
                {"kind": "BAYI_KODU", "pattern": BAYI, "proposal_id": "prop-1"},
                {"kind": "KOTU", "pattern": "(a+)+"},
            ],
        )
    ]
    with proje_icinde(P1):
        s1 = mirror.tur(engine, P1, gateway_mode="live")
        mirror.tur(engine, P1, gateway_mode="live")  # aynı feed tekrar: idempotent
    assert s1.hata is None and s1.feed_olay == 1
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT project_id, policy_version, desenler, reddedilen, feed_seq "
                "FROM guard_pii_desen"
            )
        ).all()
        assert depo.imlec_oku(c, P1) == "c1"
    assert rows == [(P1, "p-3", [{"kind": "BAYI_KODU", "pattern": BAYI}], 1, "s1")]
    assert _denetimler(engine, "agent_probe.pii_desen_yayini") == [
        {"policy_version": "p-3", "desen": 1, "reddedilen": 1}
    ]
    # Önbellek feed yazınca geçersiz kılındı; P2'de desen yok.
    assert [r.kind for r in ek_desenler(P1)] == ["BAYI_KODU"]
    assert ek_desenler(P2) == ()

    # Yeni sürüm desenleri kaldırır → ek desen bırakılır.
    ap.feed = [_politika("s2", desenler=[], pv="p-4")]
    ap.feed_imlec = "c2"
    with proje_icinde(P1):
        mirror.tur(engine, P1, gateway_mode="live")
    assert ek_desenler(P1) == ()


def test_feed_politika_pid_uyusmazligi_yazilmaz(engine: Engine, ap: SahteAp) -> None:
    ap.feed = [_politika("s1", pid=P2, olay_pid=P1)]
    with proje_icinde(P1):
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.hata is None
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM guard_pii_desen")).scalar_one() == 0
        assert depo.imlec_oku(c, P1) == "c1"
    assert _denetimler(engine, "agent_probe.pid_uyusmazligi") == [
        {"kanal": "feed", "seq": "s1", "tur": "policy.published"}
    ]


def test_feed_politika_ozet_uyusmazligi_yazilmaz(engine: Engine, ap: SahteAp) -> None:
    ap.feed = [_politika("s1", ozet="sha256:" + "0" * 64)]
    with proje_icinde(P1):
        mirror.tur(engine, P1, gateway_mode="live")
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM guard_pii_desen")).scalar_one() == 0
        assert depo.imlec_oku(c, P1) == "c1"
    reddi = _denetimler(engine, "agent_probe.pii_desen_reddi")
    assert reddi == [
        {"seq": "s1", "policy_version": "p-3", "neden": "ozet_uyusmazligi", "desen": 1}
    ]
    assert BAYI not in json.dumps(reddi)  # desen metni denetime yazılmaz


def test_feed_politika_bozuk_veri_imleci_kilitlemez(engine: Engine, ap: SahteAp) -> None:
    bozuk = _politika("s1")
    bozuk["data"]["pii_patterns"] = "hepsi"
    bozuk2 = _politika("s2")
    bozuk2["data"] = {"policy_version": "p-9; DROP"}
    ap.feed = [bozuk, bozuk2, _politika("s3")]
    with proje_icinde(P1):
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.hata is None and s.feed_olay == 3
    with engine.connect() as c:
        assert depo.imlec_oku(c, P1) == "c1"
        assert c.execute(text("SELECT feed_seq FROM guard_pii_desen")).scalars().all() == ["s3"]
    assert _denetimler(engine, "agent_probe.pii_desen_reddi") == [
        {"seq": "s1", "policy_version": "p-3", "neden": "sema"},
        {"seq": "s2", "policy_version": None, "neden": "sema"},
    ]


def test_feed_politika_yazim_hatasi_feedi_kilitlemez(
    engine: Engine, ap: SahteAp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Yazım hatası (NUL içeren jsonb, doğrulayıcı atlatıldı) yalnız o olayı geri alır: savepoint,
    `pii_desen_reddi{neden: yazim}`, sayfanın diğer olayları ve imleç yazılır."""
    from tp_core.integrations.agent_probe.guard import pii_desen

    gercek = pii_desen.suz

    def _nul(ogeler: Any) -> tuple[list[dict[str, str]], int]:
        desenler, red = gercek(ogeler)
        if ogeler and ogeler[0].kind == "NUL_TURU":
            return [{"kind": "NUL_TURU", "pattern": "BY\x00-[0-9]{5}"}], red
        return desenler, red

    monkeypatch.setattr(pii_desen, "suz", _nul)
    ap.feed = [
        _politika("s1", desenler=[{"kind": "NUL_TURU", "pattern": BAYI}]),
        _politika("s2", pv="p-4"),
    ]
    with proje_icinde(P1):
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.hata is None and s.feed_olay == 2
    with engine.connect() as c:
        assert depo.imlec_oku(c, P1) == "c1"
        assert c.execute(text("SELECT feed_seq FROM guard_pii_desen")).scalars().all() == ["s2"]
    assert _denetimler(engine, "agent_probe.pii_desen_reddi") == [
        {"seq": "s1", "policy_version": "p-3", "neden": "yazim"}
    ]


def _inceleme_sonucu(seq: str, feedback_id: str) -> dict[str, Any]:
    return {
        "seq": seq,
        "type": "review.resolved",
        "ts": datetime.now(UTC).isoformat(),
        "project_id": P1,
        "data": {"feedback_id": feedback_id, "check_id": CHECK, "outcome": "rejected"},
    }


def test_feed_bilinmeyen_feedback_id_hatasiz_yok_sayilir(engine: Engine, ap: SahteAp) -> None:
    """E2E 2026-12-26 B-03: AP arayüzünden açılan incelemenin `review.resolved` olayı TP'nin
    bilmediği `feedback_id` taşır: tur hata vermez, denetime yazılmaz, imleç ilerler. TP'nin
    kendi isteğinin sonucu denetime yazılmaya devam eder."""
    bilinen = "APF-01JF8Q0000000000000000TPF1"
    with engine.begin() as c:
        append_audit(
            c,
            "kullanici",
            "guard.inceleme_istegi",
            "requirement:x",
            {"check_id": CHECK, "feedback_id": bilinen},
            project_id=P1,
        )
    ap.feed = [
        _inceleme_sonucu("s1", "APF-01JF8Q0000000000000000AP01"),
        _inceleme_sonucu("s2", bilinen),
    ]
    with proje_icinde(P1):
        sonuc = mirror.tur(engine, P1, gateway_mode="live")
    assert sonuc.hata is None and sonuc.feed_olay == 2
    sonuclar = _denetimler(engine, "guard.inceleme_sonucu")
    assert [d["feedback_id"] for d in sonuclar] == [bilinen]
    with engine.connect() as c:
        assert depo.imlec_oku(c, P1) == "c1"
