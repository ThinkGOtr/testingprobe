"""Kod review tur 3 TP düzeltmeleri: koruma modunda AP'nin `degraded` + `block`/`redact` kararı
bağlayıcıdır (mimar Y3-E1); `403 cross_org` / `invalid_caller` / `sa_mismatch` gereksinim
girdisinde `defer_then_open` ile açık geçmez (güvenlik T3-Ö4)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import Engine

from tp_core.features.ap_guard import isler
from tp_core.gateway.errors import GuardErtele
from tp_core.integrations.agent_probe.guard import depo, motor
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.integrations.agent_probe.guard import kancalar as kc
from tp_core.ports import GuardDecision
from tp_core.proje import mevcut_pid
from tp_core.workflow.jobs import PermanentJobError

from .test_ap_guard_girdi import CID, _ap, _baglam  # noqa: F401
from .test_ap_guard_k2 import H, _denetle, _gereksinim, _skor, _yanit

# ------------------------------------------------------------------ Y3-E1


@pytest.mark.parametrize("karar", ["block", "redact"])
@pytest.mark.parametrize("neden", ["budget", "quota"])
def test_y3e1_bagli_sonuc_siki_karari_korur(karar: str, neden: str) -> None:
    k = GuardDecision(
        decision=karar,
        kaynak="ap",
        mode="enforce",
        check_id=CID,
        degraded=True,
        degraded_reason=neden,
    )
    y = GuardDecision(decision="allow", kaynak="tp-t0", mode="tp")
    s = motor.bagli_sonuc(motor.GuardSonucu("http", k, y), "enforce")
    assert not s.erisilemedi and s.karar.decision == karar and s.karar.kaynak == "ap"
    assert s.karar.check_id == CID


@pytest.mark.parametrize("neden", ["budget", "error"])
def test_y3e1_asistan_arac_sonucu_degraded_block_karantina(engine: Engine, neden: str) -> None:
    _ap("enforce")
    _yanit("block", degraded=True, reason=neden)
    sonuc = kc.GuardGatewayKancasi().on_tool_result(
        purpose="assistant", mode="live", tool="jira_ara", result="temiz görünen", workflow_id=None
    )
    assert sonuc is not None and sonuc.startswith("[karantina]") and CID in sonuc


def test_y3e1_asistan_soru_cevap_degraded_block_engeller(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")
    from tp_core.features.assistant import ap_denetim

    _ap("enforce")
    _yanit("block", degraded=True, reason="budget")
    for yon in ("soru", "cevap"):
        b = ap_denetim.birlestir(_skor("gec"), ap_denetim.baslat("x", yon, uuid.uuid4()), yon)
        assert b.skor.karar == "engelle" and b.check_id == CID and not b.ap_erisilemedi
        assert b.ap_engel


def test_y3e1_degraded_allow_hala_erisilemez(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")
    from tp_core.features.assistant import ap_denetim

    _ap("enforce")
    _yanit("allow", degraded=True, reason="budget")
    b = ap_denetim.birlestir(_skor("gec"), ap_denetim.baslat("x", "soru", uuid.uuid4()), "soru")
    assert b.skor.karar == "gec" and b.ap_erisilemedi


def test_y3e1_codegen_degraded_block_pr_acilmaz(engine: Engine) -> None:
    _ap("enforce")
    _yanit("block", degraded=True, reason="budget")
    m = kc.kod_kontrolu(
        mevcut_pid(), icerik="def test_a():\n    assert 1\n", dosya="a.py", gateway_mode="live"
    )
    assert m is not None and CID in m


def test_y3e1_telafi_degraded_block_engel_yazar(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")
    _ap("enforce")
    rid = _gereksinim(engine)
    _yanit("block", degraded=True, reason="budget")
    sonuc = isler.telafi({"requirement_id": str(rid), "kaynak_hash": H}, son_deneme=False)
    assert sonuc["decision"] == "block"
    with engine.connect() as c:
        son = depo.son_karar(c, mevcut_pid(), rid)
    assert son is not None and son.decision == "block"


def test_y3e1_gereksinim_girdisi_degraded_block_engeller(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")
    _ap("enforce", on_unavailable="defer_then_open")
    rid = _gereksinim(engine)
    _yanit("block", degraded=True, reason="budget")
    with pytest.raises(PermanentJobError):
        _denetle(engine, rid)


# ------------------------------------------------------------------ T3-Ö4


def _yanlis(kod: str) -> dict:
    s: dict = {"n": 0, "bildirim": []}

    def h(req: httpx.Request) -> httpx.Response:
        s["n"] += 1
        return httpx.Response(403, json={"error": kod})

    ist.istemci_ayarla(
        ist.HttpAgentProbe(
            token=lambda a: "t",
            transport=httpx.MockTransport(h),
            devre_acildi=lambda p: None,
            yapilandirma_bildirimi=lambda p, d, k: s["bildirim"].append(k),
        )
    )
    return s


def _ertelenmis() -> dict:
    eski = (datetime.now(UTC) - timedelta(minutes=40)).isoformat()
    return {"guard_ertele": {"ilk": eski, "sayac": 3}}


@pytest.mark.parametrize("kod", ["cross_org", "invalid_caller"])
def test_t3o4_yanlis_yapilandirma_defer_then_open_acik_gecmez(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, kod: str
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")
    _ap("enforce", on_unavailable="defer_then_open")
    s = _yanlis(kod)
    rid = _gereksinim(engine)
    # Erteleme penceresinde: iş ertelenir (yapılandırma düzelirse sonraki denemede geçer).
    with pytest.raises(GuardErtele):
        _denetle(engine, rid)
    # Pencere doldu: `defer_then_open` olsa da açık geçmez, iş kapanır.
    with pytest.raises(PermanentJobError, match="yapılandırması hatalı"):
        _denetle(engine, rid, _ertelenmis())
    assert kod in s["bildirim"]


def test_t3o4_erisilemezlikte_defer_then_open_degismedi(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_MODEL_MODE", "live")
    _ap("enforce", on_unavailable="defer_then_open")
    _yanit(durum=503)
    rid = _gereksinim(engine)
    assert _denetle(engine, rid, _ertelenmis()).karar == "denetlenmedi"
