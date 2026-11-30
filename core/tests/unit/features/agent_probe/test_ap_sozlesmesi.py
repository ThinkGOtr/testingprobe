"""Ajan testi `ap-eval-v1` sözleşmesine geçiş (v4.1 §5.4d), `urun_kodu → ai_system_id` göçü.

Varsayılan port (`TpAgentProbe`) + proje kurulum görünümü (`SabitApKurulumKaynagi`) + AP taklidi
(`httpx.MockTransport`). Kaynak: AP kurulu → `ap`; AP yok, üretim → `yok` (sim çalışmaz);
REPLAY / `TP_AGENT_PROBE=sim` / demo → `sim`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.unit.features.cases.helpers import login, rol_ol
from tp_core.features.agent_probe import goc
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe import set_agent_probe_factory
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.integrations.agent_probe.guard import kip
from tp_core.models import Requirement, session_scope
from tp_core.proje import mevcut_pid

TICKET = "APT-01JF8Q0000000000000000ABCD"
SISTEMLER = (
    k.AiSistemi(id="tp-assistant", ad="Testing Probe Asistanı"),
    k.AiSistemi(id="bayi-bot", ad="Bayi Asistanı", aciklama="Bayi soruları"),
)


class SahteAp:
    def __init__(self) -> None:
        self.istekler: list[tuple[str, str, dict[str, Any] | None]] = []
        self.durum = "queued"
        self.sonuc: dict[str, Any] | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        govde = json.loads(req.content) if req.content else None
        self.istekler.append((req.method, req.url.path, govde))
        if req.method == "POST" and req.url.path == "/v1/agent-tests":
            self.ref = govde["requirement_ref"]
        bilet = {
            "ticket_id": TICKET,
            "ai_system_id": "bayi-bot",
            "requirement_ref": self.ref,
            "durum": self.durum,
            "ozet": f"AP: {self.durum}",
            "simulasyon": False,
            "url": f"https://ap.test/agent-tests/{TICKET}",
        }
        if self.sonuc:
            bilet["sonuc"] = self.sonuc
        return httpx.Response(200 if req.method == "GET" else 202, json=bilet)


@pytest.fixture
def ap_kurulu(monkeypatch: pytest.MonkeyPatch, db) -> Iterator[SahteAp]:
    monkeypatch.delenv("TP_AGENT_PROBE", raising=False)
    monkeypatch.setattr(kip, "model_kipi", lambda: "live")
    sahte = SahteAp()
    ist.istemci_ayarla(
        ist.HttpAgentProbe(token=lambda a: "t", transport=httpx.MockTransport(sahte))
    )
    k.kaynak_ayarla(
        k.SabitApKurulumKaynagi(
            {
                mevcut_pid(): k.ApKurulum(
                    pid=mevcut_pid(),
                    onay=True,
                    ap_url="https://ap.test",
                    org_id="0123456789ab",
                    ai_systems=SISTEMLER,
                )
            }
        )
    )
    set_agent_probe_factory(None)
    yield sahte
    ist.istemci_ayarla(None)
    k.kaynak_ayarla(None)


@pytest.fixture
def ap_yok(monkeypatch: pytest.MonkeyPatch, db) -> Iterator[None]:
    monkeypatch.delenv("TP_AGENT_PROBE", raising=False)
    monkeypatch.delenv("TP_DEMO_MODE", raising=False)
    monkeypatch.setattr(kip, "model_kipi", lambda: "live")
    k.kaynak_ayarla(k.SabitApKurulumKaynagi({}))
    set_agent_probe_factory(None)
    yield
    k.kaynak_ayarla(None)


@pytest.fixture
def roller(make_user) -> dict:
    return {"analyst": make_user("analyst"), "tester": make_user("tester")}


def _bagla(api: TestClient, roller: dict, rid, kod) -> Any:
    rol_ol(api, roller["analyst"])
    r = api.put(f"/requirements/{rid}/agent-product", json={"urun_kodu": kod})
    rol_ol(api, roller["tester"])
    return r


def test_ap_kurulu_urunler_home_ai_sistemlerinden(
    api: TestClient, roller: dict, ap_kurulu: SahteAp
) -> None:
    login(api, roller["analyst"])
    v = api.get("/agent-probe/products").json()
    assert v["kaynak"] == "ap" and not v["simulasyon"] and not v["genisletilebilir"]
    assert [u["kod"] for u in v["urunler"]] == ["bayi-bot"]  # TP Asistanı listelenmez


def test_ap_ajan_testi_gecer_gereksinim_tamamlanir(
    api: TestClient, roller: dict, ap_kurulu: SahteAp, make_requirement
) -> None:
    login(api, roller["analyst"])
    rid = make_requirement()
    r = _bagla(api, roller, rid, "bayi-bot")
    assert r.status_code == 200, r.text
    assert r.json()["ai_system_id"] == "bayi-bot" and r.json()["kaynak"] == "ap"
    r = api.post(f"/requirements/{rid}/agent-test")
    assert r.status_code == 202, r.text
    talep = r.json()["talep"]
    assert talep["talep_no"] == TICKET and talep["ai_system_id"] == "bayi-bot"
    assert talep["simulasyon"] is False
    yontem, yol, govde = ap_kurulu.istekler[0]
    assert (yontem, yol) == ("POST", "/v1/agent-tests")
    assert govde["ai_system_id"] == "bayi-bot"
    assert govde["requirement_ref"] == {"key": "TPD-4", "id": str(rid)}
    assert govde["locale"] == "tr" and len(govde["content_hash"]) >= 8

    ap_kurulu.durum = "running"
    v = api.post(f"/requirements/{rid}/agent-test/refresh").json()
    assert v["talep"]["durum"] == "running"
    assert ap_kurulu.istekler[-1][:2] == ("GET", f"/v1/agent-tests/{TICKET}")
    ap_kurulu.durum = "passed"
    ap_kurulu.sonuc = {"overall": 88, "pass_rate": 1.0, "cases": 5}
    v = api.post(f"/requirements/{rid}/agent-test/refresh").json()
    assert v["talep"]["durum"] == "passed" and v["talep"]["surec"] == "tamamlandi"
    assert v["talep"]["sonuc"]["gecen"] == 5 and v["talep"]["sonuc"]["overall"] == 88
    with session_scope() as s:
        assert s.get(Requirement, rid).durum == "done"


def test_ap_erisilemez_503(api: TestClient, roller: dict, ap_kurulu: SahteAp, make_requirement):
    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t", transport=httpx.MockTransport(lambda r: httpx.Response(502))
        )
    )
    login(api, roller["analyst"])
    rid = make_requirement()
    _bagla(api, roller, rid, "bayi-bot")
    assert api.post(f"/requirements/{rid}/agent-test").status_code == 503


def test_serbest_metin_gereksinim_ap_de_baslatilamaz(
    api: TestClient, roller: dict, ap_kurulu: SahteAp, make_requirement
) -> None:
    login(api, roller["analyst"])
    rid = make_requirement(jira_key=None)
    _bagla(api, roller, rid, "bayi-bot")
    assert api.post(f"/requirements/{rid}/agent-test").status_code == 503
    assert ap_kurulu.istekler == []


def test_ap_yok_uretimde_sim_calismaz(
    api: TestClient, roller: dict, ap_yok: None, make_requirement
) -> None:
    login(api, roller["analyst"])
    v = api.get("/agent-probe/products").json()
    assert v["kaynak"] == "yok" and v["genisletilebilir"] and v["urunler"] == []
    assert v["mesaj"] == "Agent Probe ile genişletilebilir"
    rid = make_requirement()
    g = api.get(f"/requirements/{rid}/agent-test").json()
    assert g["genisletilebilir"] and not g["baslatilabilir"]


@pytest.mark.parametrize("kosul", ["replay", "env", "demo"])
def test_sim_yalniz_replay_gelistirici_demo(
    api: TestClient, roller: dict, ap_yok: None, monkeypatch: pytest.MonkeyPatch, kosul: str
) -> None:
    if kosul == "replay":
        monkeypatch.setattr(kip, "model_kipi", lambda: "replay")
    elif kosul == "env":
        monkeypatch.setenv("TP_AGENT_PROBE", "sim")
    else:
        monkeypatch.setenv("TP_DEMO_MODE", "1")
    login(api, roller["analyst"])
    v = api.get("/agent-probe/products").json()
    assert v["kaynak"] == "sim" and v["simulasyon"] and v["urunler"]


# ------------------------------------------------------------------ göç


def _ekle(engine, kod: str, n: int = 1) -> list:
    rids = []
    with engine.begin() as c:
        for i in range(n):
            rid = c.execute(
                text(
                    "INSERT INTO requirement (project_id, kaynak, baslik, kaynak_hash) "
                    "VALUES (:p, 'free_text', 'x', 'h') RETURNING id"
                ),
                {"p": mevcut_pid()},
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO ajan_urunu_baglantisi (project_id, requirement_id, urun_kodu, "
                    "baglayan) VALUES (:p, :r, :k, 'a')"
                ),
                {"p": mevcut_pid(), "r": rid, "k": kod},
            )
            c.execute(
                text(
                    "INSERT INTO ajan_testi_talebi (project_id, requirement_id, urun_kodu, "
                    "talep_no) VALUES (:p, :r, :k, :t)"
                ),
                {"p": mevcut_pid(), "r": rid, "k": kod, "t": f"APT-2026-{kod}-{i}"},
            )
            rids.append(rid)
    return rids


def _degerler(engine, tablo: str) -> dict[str, set]:
    with engine.connect() as c:
        rows = c.execute(
            text(f"SELECT urun_kodu, ai_system_id FROM {tablo} WHERE project_id = :p"),
            {"p": mevcut_pid()},
        ).all()
    out: dict[str, set] = {}
    for r in rows:
        out.setdefault(r.urun_kodu, set()).add(r.ai_system_id)
    return out


def test_goc_dry_run_apply_idempotent_geri_al(engine) -> None:
    pid = mevcut_pid()
    _ekle(engine, "destek-asistani", 2)
    _ekle(engine, "bayi-bot")
    _ekle(engine, "eski-urun")
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ai_sistemi_eslemesi (project_id, urun_kodu, ai_system_id, olusturan)"
                " VALUES (:p, 'destek-asistani', 'destek-bot', 'test')"
            ),
            {"p": pid},
        )
    with engine.connect() as c:
        plan = goc.planla(c, pid, ["bayi-bot", "destek-bot"])
    assert plan.eslemeler == {"destek-asistani": "destek-bot"}
    assert plan.oneriler == {"bayi-bot": "bayi-bot"} and plan.eslesmeyen == ["eski-urun"]
    assert plan.guncellenecek == {"ajan_urunu_baglantisi": 3, "ajan_testi_talebi": 3}
    assert _degerler(engine, "ajan_urunu_baglantisi")["bayi-bot"] == {None}  # dry-run yazmaz

    with engine.begin() as c:
        goc.uygula(c, pid, ["bayi-bot", "destek-bot"])
    for t in goc.TABLOLAR:
        d = _degerler(engine, t)
        assert d == {
            "destek-asistani": {"destek-bot"},
            "bayi-bot": {"bayi-bot"},
            "eski-urun": {None},
        }
    with engine.connect() as c:
        assert goc.eslemeler(c, pid)["bayi-bot"] == "bayi-bot"  # öneri tabloya yazıldı
        assert goc.planla(c, pid, []).guncellenecek == {
            "ajan_urunu_baglantisi": 0,
            "ajan_testi_talebi": 0,
        }
    with engine.begin() as c:
        assert goc.geri_al(c, pid) == {"ajan_urunu_baglantisi": 3, "ajan_testi_talebi": 3}
        assert goc.geri_al(c, pid) == {"ajan_urunu_baglantisi": 0, "ajan_testi_talebi": 0}
    assert _degerler(engine, "ajan_testi_talebi")["destek-asistani"] == {None}


def test_okuma_tarafi_kolon_esleme_urun_kodu(engine) -> None:
    from tp_core.features.agent_probe import service
    from tp_core.models.agent_probe_feature import AjanUrunuBaglantisi

    pid = mevcut_pid()
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO ai_sistemi_eslemesi (project_id, urun_kodu, ai_system_id, olusturan)"
                " VALUES (:p, 'eski', 'yeni-bot', 'test')"
            ),
            {"p": pid},
        )
    with session_scope() as s:
        assert service.ai_system_id(s, AjanUrunuBaglantisi(urun_kodu="eski")) == "yeni-bot"
        assert service.ai_system_id(s, AjanUrunuBaglantisi(urun_kodu="x")) == "x"
        assert (
            service.ai_system_id(s, AjanUrunuBaglantisi(urun_kodu="eski", ai_system_id="kolon"))
            == "kolon"
        )
