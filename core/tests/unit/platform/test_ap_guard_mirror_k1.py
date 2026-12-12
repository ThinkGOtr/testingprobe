"""Kod review tur 1 (TP E2/E3, mimar Ö9): outbox kafa-hattı tıkanması, bayt bütçesi, guard_dusus
dedupe, silme kuyruğunun süresizliği/önceliği ve `skipped_legacy`."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine, text

from tests.unit.platform.test_ap_guard_mirror import P1, _ai_call, _ap, _bekleyen
from tests.unit.platform.test_ap_guard_mirror import projeler as projeler
from tp_core.features.ap_guard import mirror
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe.guard import depo
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.proje import proje_icinde


class Ap:
    """Yol bazlı sahte AP; `events` ve `silme` işleyicileri testte değiştirilir."""

    def __init__(self) -> None:
        self.istekler: list[tuple[str, Any, int]] = []
        self.events = lambda govde: httpx.Response(
            200, json={"accepted": len(govde["events"]), "duplicates": 0}
        )
        self.silme = lambda govde: httpx.Response(
            200,
            json={
                "deleted": govde["interaction_ids"],
                "already_deleted": [],
                "not_found": [],
                "skipped_legacy": 0,
            },
        )
        self.durum: int | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        govde = json.loads(req.content) if req.content else None
        self.istekler.append((req.url.path, govde, len(req.content or b"")))
        if self.durum is not None:
            return httpx.Response(self.durum, json={"error": "invalid_caller"})
        if req.url.path == "/v1/guard/events":
            return self.events(govde)
        if req.url.path == "/v1/interactions:delete-content":
            return self.silme(govde)
        if req.url.path == "/v1/guard/feed":
            return httpx.Response(200, json={"events": [], "next_cursor": "c1", "has_more": False})
        return httpx.Response(404, json={"error": "not_found"})

    def yol(self, yol: str) -> list[tuple[str, Any, int]]:
        return [i for i in self.istekler if i[0] == yol]


@pytest.fixture
def ap(projeler: None) -> Ap:
    s = Ap()
    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(s), devre_acildi=lambda pid: None
        )
    )
    mirror.geri_cekilmeyi_sifirla()
    yield s
    mirror.geri_cekilmeyi_sifirla()


def _silme(engine: Engine, n: int, *, yas_gun: float = 0) -> list[uuid.UUID]:
    out = []
    with engine.begin() as c:
        for _ in range(n):
            oid = uuid.uuid4()
            c.execute(
                text(
                    "INSERT INTO guard_outbox (id, project_id, tur, kaynak_tablo, kaynak_id, "
                    "system, meta, olusturma) VALUES (:i, :p, 'silme', 'asistan_mesaj', :k, "
                    "'tp.assistant', '{\"neden\": \"tp_conversation_deleted\"}', :t)"
                ),
                {
                    "i": oid,
                    "p": P1,
                    "k": uuid.uuid4(),
                    "t": datetime.now(UTC) - timedelta(days=yas_gun),
                },
            )
            out.append(oid)
    return out


def _sonuclar(engine: Engine, tur: str | None = None) -> list[tuple[str, str | None]]:
    kosul = "AND o.tur = :t" if tur else ""
    with engine.connect() as c:
        return [
            (r[0], r[1])
            for r in c.execute(
                text(
                    "SELECT g.sonuc, g.hata FROM guard_gonderildi g JOIN guard_outbox o "
                    f"ON o.id = g.outbox_id WHERE o.project_id = :p {kosul} ORDER BY g.olusturma"
                ),
                {"p": P1, "t": tur},
            )
        ]


def _olay_sayisi(engine: Engine, eylem: str) -> int:
    with engine.connect() as c:
        return int(
            c.execute(
                text("SELECT count(*) FROM audit_event WHERE eylem = :e"), {"e": eylem}
            ).scalar_one()
        )


# ------------------------------------------------------------------ duman 4 E-1


def test_replay_model_kipinde_kopru_bosaltir_ve_feed_ceker(
    engine: Engine, ap: Ap, monkeypatch: pytest.MonkeyPatch
) -> None:
    """VM'deki gibi `TP_MODEL_MODE=replay` ve `TP_AGENT_PROBE` boş: periyodik iş (`gateway_mode`
    vermeden) outbox'ı boşaltır ve feed'i çeker; köprü yalnız `TP_AGENT_PROBE=sim` ile durur."""
    from tp_core.integrations.agent_probe.guard import kip

    monkeypatch.setenv("TP_MODEL_MODE", "replay")
    monkeypatch.setenv("TP_AGENT_PROBE", "")
    monkeypatch.setattr(kip, "model_kipi", lambda: "replay")
    with proje_icinde(P1):
        _ai_call(engine, 2)
        monkeypatch.setenv("TP_AGENT_PROBE", "sim")
        s = mirror.tur(engine, P1)
        assert s.kip == "sim" and s.gonderilen == 0 and ap.istekler == []
        assert _bekleyen(engine, P1) == 2
        monkeypatch.setenv("TP_AGENT_PROBE", "")
        s = mirror.tur(engine, P1)
    assert s.kip == "http" and s.hata is None and s.gonderilen == 2
    assert _bekleyen(engine, P1) == 0
    assert len(ap.yol("/v1/guard/events")) == 1 and len(ap.yol("/v1/guard/feed")) == 1


# ------------------------------------------------------------------ E2


def test_zehirli_ilk_satir_sonrakileri_engellemez(engine: Engine, ap: Ap) -> None:
    with proje_icinde(P1):
        ids = _ai_call(engine, 6)
        with engine.connect() as c:
            zehirli = str(depo.bekleyenler(c, P1, limit=1)[0].id)

        def events(govde: dict[str, Any]) -> httpx.Response:
            if any(e["event_id"] == zehirli for e in govde["events"]):
                return httpx.Response(400, json={"error": "invalid_request"})
            return httpx.Response(200, json={"accepted": len(govde["events"]), "duplicates": 0})

        ap.events = events
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert len(ids) == 6
    assert s.hata is None and s.gonderilen == 5 and s.reddedilen == 1
    sonuc = _sonuclar(engine)
    assert sorted(x[0] for x in sonuc) == ["accepted"] * 5 + ["rejected"]
    assert ("rejected", "kalici:400:invalid_request") in sonuc
    assert _bekleyen(engine, P1) == 0
    assert len(ap.yol("/v1/guard/events")) > 1  # parti bölünerek yeniden denendi


def test_bir_mb_ustu_parti_bayt_butcesiyle_bolunur(engine: Engine, ap: Ap) -> None:
    from tp_core.audit import PgCallRecorder

    rec = PgCallRecorder(engine)
    with proje_icinde(P1):
        for i in range(45):  # ~30 KB × 45 ≈ 1.35 MB
            rec.record_ai_call(
                {
                    "amac": "case_review",
                    "saglayici": "fake",
                    "model": "m",
                    "mod": "live",
                    "cikti": {"sonuc": f"{i} " + "lorem ipsum " * 2600},
                    "ek": {"guard_mirror": {"system": "tp.case_review", "channel": "output"}},
                }
            )
        s = mirror.tur(engine, P1, gateway_mode="live")
    istekler = ap.yol("/v1/guard/events")
    assert s.gonderilen == 45 and len(istekler) >= 2
    assert all(boyut < 1_000_000 for _, _, boyut in istekler)


def test_guard_dusus_durum_degisiminde_bir_kez(engine: Engine, ap: Ap) -> None:
    with proje_icinde(P1):
        _ai_call(engine, 2)
        ap.durum = 401
        for _ in range(3):
            s = mirror.tur(engine, P1, gateway_mode="live")
            assert s.hata == "yapilandirma:invalid_caller"
    assert _olay_sayisi(engine, "agent_probe.guard_dusus") == 1
    assert _bekleyen(engine, P1) == 2


def test_uc_yok_yalniz_o_turu_bekletir(engine: Engine, ap: Ap) -> None:
    ap.silme = lambda govde: httpx.Response(404, json={"error": "not_found"})
    with proje_icinde(P1):
        silme = _silme(engine, 2)
        _ai_call(engine, 3)
        s = mirror.tur(engine, P1, gateway_mode="live")
        mirror.tur(engine, P1, gateway_mode="live")
    assert s.gonderilen == 3 and s.hata is None
    with engine.connect() as c:
        kalan = {o.id for o in depo.bekleyenler(c, P1, limit=100)}
    assert kalan == set(silme)
    assert _olay_sayisi(engine, "agent_probe.guard_dusus") == 1


def test_silme_kalici_4xx_reddedilir(engine: Engine, ap: Ap) -> None:
    ap.silme = lambda govde: httpx.Response(409, json={"error": "conflict"})
    with proje_icinde(P1):
        _silme(engine, 1)
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.reddedilen == 1 and _sonuclar(engine, "silme")[0][0] == "rejected"


# ------------------------------------------------------------------ E3


def test_silme_eskimez_ve_ust_sinirdan_etkilenmez(
    engine: Engine, ap: Ap, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mirror, "UST_SINIR", 2)
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({}))  # AP yok: gönderim yok, eskime var
    with proje_icinde(P1):
        eski = _silme(engine, 1, yas_gun=8)
        yeni = _silme(engine, 4)
        with engine.begin() as c:
            for _ in range(4):
                depo.outbox_ekle(
                    c,
                    P1,
                    tur="guard_event",
                    kaynak_tablo="ai_call",
                    kaynak_id=uuid.uuid4(),
                    system="tp.x",
                )
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.kip == "tp" and s.eskiyen == 2  # yalnız guard_event'ler üst sınıra takıldı
    with engine.connect() as c:
        kalan = {o.id for o in depo.bekleyenler(c, P1, limit=100, turler=["silme"])}
    assert kalan == set(eski + yeni)
    assert ap.istekler == []
    assert s.silme_bekleyen == 5
    assert _olay_sayisi(engine, "agent_probe.silme_birikti") == 1  # en eskisi > 24 saat


def test_silme_once_ve_guard_kapaliyken_ap_kuruluysa_gider(engine: Engine, ap: Ap) -> None:
    from dataclasses import replace

    k.kaynak_ayarla(k.SabitApKurulumKaynagi({P1: replace(_ap(P1), state="off")}))
    with proje_icinde(P1):
        _ai_call(engine, 2)
        _silme(engine, 2)
        s = mirror.tur(engine, P1, gateway_mode="live")
    assert s.kip == "tp"
    assert [i[0] for i in ap.istekler] == ["/v1/interactions:delete-content"]
    assert s.silme_gonderilen == 2 and _bekleyen(engine, P1) == 2  # guard_event'ler bekler


def test_skipped_legacy_tamamlanmis_sayilmaz(engine: Engine, ap: Ap) -> None:
    ap.silme = lambda govde: httpx.Response(
        200,
        json={
            "deleted": govde["interaction_ids"][:1],
            "already_deleted": [],
            "not_found": [],
            "skipped_legacy": len(govde["interaction_ids"]) - 1,
        },
    )
    with proje_icinde(P1):
        _silme(engine, 3)
        s1 = mirror.tur(engine, P1, gateway_mode="live")
        s2 = mirror.tur(engine, P1, gateway_mode="live")
    assert s1.silme_gonderilen == 1 and s1.silme_legacy == 2
    assert len(ap.yol("/v1/interactions:delete-content")) == 1  # 2. turda geri çekilmede
    assert s2.silme_legacy == 0
    with engine.connect() as c:
        assert len(depo.bekleyenler(c, P1, limit=10, turler=["silme"])) == 2
    assert _olay_sayisi(engine, "agent_probe.silme_atlandi") == 1
    mirror.geri_cekilmeyi_sifirla()
    with proje_icinde(P1):
        mirror.tur(engine, P1, gateway_mode="live")
    assert len(ap.yol("/v1/interactions:delete-content")) == 2  # geri çekilme bitince yeniden
    assert _olay_sayisi(engine, "agent_probe.silme_atlandi") == 1  # günde bir
