"""AP Guard geçit kancaları (v4.1 §5.4): yerleşim, idempotensi, REPLAY değişmezliği."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest

from tp_core.gateway import load_schema
from tp_core.gateway.core import FINAL_TOOL
from tp_core.gateway.errors import BudgetExceeded, GuardEngeli
from tp_core.gateway.guard_kancasi import GatewayGuard, NoOpGuard
from tp_core.gateway.replay import MISS_FILE
from tp_core.gateway.testing import text_response, tool_response
from tp_core.ports import ModelMessage

from .test_agent import KEY as AKEY
from .test_agent import MSGS as AMSGS
from .test_agent import OUTPUT as AOUT
from .test_agent import TOOLS, Browser

VALID = {"questions": [], "verdict": "ready", "summary": "Hazır."}
MSGS = [ModelMessage(role="user", content="TPD-4 Bayi girişi")]
KEY = {"name": "TPD-4", "jira_key": "TPD-4"}


class Kayitci:
    def __init__(
        self,
        *,
        engel: bool = False,
        karantina: str | None = None,
        arac_engel: str | None = None,
        mirror: bool = False,
    ) -> None:
        self.cagrilar: list[tuple[str, dict]] = []
        self.engel, self.karantina, self.arac_engel, self.mirror = (
            engel,
            karantina,
            arac_engel,
            mirror,
        )

    def on_call(self, **kw: Any):
        self.cagrilar.append(("call", kw))
        if self.engel:
            raise GuardEngeli("AP engelledi: APG-TEST", check_id="APG-TEST")
        return {"kip": "tp", "decision": "allow", "check_id": None}

    def on_tool_call(self, **kw: Any):
        self.cagrilar.append(("tool_call", kw))
        return self.arac_engel

    def on_tool_result(self, **kw: Any):
        self.cagrilar.append(("tool_result", kw))
        return self.karantina

    def on_output(self, **kw: Any):
        self.cagrilar.append(("output", kw))
        return {"guard_mirror": {"system": f"tp.{kw['purpose']}"}} if self.mirror else None


def _call(gw, rules_dir, call_id=None):
    return gw.call(
        "requirement_review",
        "requirement-review",
        MSGS,
        load_schema(rules_dir, "requirement_review"),
        replay_key=KEY,
        call_id=call_id,
    )


def test_protokol() -> None:
    assert isinstance(Kayitci(), GatewayGuard) and isinstance(NoOpGuard(), GatewayGuard)


def test_canli_cagrida_kanca_bir_kez_ve_karar_ek_guard(make_gateway, rules_dir, recorder) -> None:
    k = Kayitci(mirror=True)
    gw, _ = make_gateway([text_response(VALID)], guard=k)
    _call(gw, rules_dir)
    assert [c[0] for c in k.cagrilar] == ["call", "output"]
    ek = recorder.ai_calls[0]["ek"]
    assert ek["guard"]["decision"] == "allow"
    assert ek["guard_mirror"] == {"system": "tp.requirement_review"}


def test_engel_butce_ve_saglayicidan_once(make_gateway, rules_dir, recorder) -> None:
    gw, provider = make_gateway([text_response(VALID)], guard=Kayitci(engel=True))
    with pytest.raises(GuardEngeli):
        _call(gw, rules_dir)
    assert provider.requests == [] and recorder.ai_calls == []


def test_tamamlanmis_cagri_yeniden_denetlenmez(make_gateway, rules_dir, recorder) -> None:
    k = Kayitci()
    gw, _ = make_gateway([text_response(VALID)], guard=k)
    cid = uuid4()
    _call(gw, rules_dir, cid)
    _call(gw, rules_dir, cid)
    assert [c[0] for c in k.cagrilar].count("call") == 1


def test_onceki_denemenin_karari_yeniden_kullanilir(make_gateway, rules_dir, recorder) -> None:
    from tp_core.gateway.errors import ProviderPermanentError

    k = Kayitci()
    gw, provider = make_gateway([ProviderPermanentError("x")], guard=k)
    cid = uuid4()
    with pytest.raises(ProviderPermanentError):
        _call(gw, rules_dir, cid)
    provider.script.append(text_response(VALID))
    _call(gw, rules_dir, cid)
    assert [c[0] for c in k.cagrilar].count("call") == 1
    assert recorder.ai_calls[-1]["ek"]["guard"]["decision"] == "allow"


def test_replay_kipinde_kanca_cagrilmaz(make_gateway, rules_dir) -> None:
    k = Kayitci(engel=True)
    gw, _ = make_gateway(mode="replay", guard=k)
    assert _call(gw, rules_dir).mode.startswith("replay")
    assert k.cagrilar == []


def test_record_kaydi_ve_replay_anahtari_kancadan_bagimsiz(make_gateway, rules_dir) -> None:
    folder = rules_dir / "replay" / "requirement_review"
    gw, _ = make_gateway([text_response(VALID)], mode="record", guard=Kayitci(mirror=True))
    _call(gw, rules_dir)
    kayitlar = sorted(f for f in folder.glob("*.json") if f.name != MISS_FILE)
    assert len(kayitlar) == 1
    icerik = kayitlar[0].read_text()
    assert "guard" not in json.loads(icerik)
    gw2, _ = make_gateway([text_response(VALID)], mode="record")  # kancasız
    _call(gw2, rules_dir)
    assert sorted(f for f in folder.glob("*.json") if f.name != MISS_FILE) == kayitlar
    sema = load_schema(rules_dir, "requirement_review")
    a = gw.replay_key_for_call(
        "requirement_review", "requirement-review", MSGS, sema, replay_key=KEY
    )
    b = gw2.replay_key_for_call(
        "requirement_review", "requirement-review", MSGS, sema, replay_key=KEY
    )
    assert a == b


def test_kanca_butce_hatasindan_once_calisir(make_gateway, rules_dir) -> None:
    from tp_core.gateway import Budget

    k = Kayitci()
    gw, _ = make_gateway([text_response(VALID)], guard=k, budget=Budget(workflow_cap_usd=0.0000001))
    with pytest.raises(BudgetExceeded):
        gw.call(
            "requirement_review",
            "requirement-review",
            MSGS,
            load_schema(rules_dir, "requirement_review"),
            replay_key=KEY,
            workflow_id=uuid4(),
        )
    assert [c[0] for c in k.cagrilar] == ["call"]


def _ajan(gw, rules_dir, browser):
    return gw.run_agent(
        "verify_and_map",
        "verify-and-map",
        AMSGS,
        TOOLS,
        browser,
        load_schema(rules_dir, "verify_and_map"),
        replay_key=AKEY,
    )


def test_ajan_arac_sonucu_karantina_ve_arac_engeli(make_gateway, rules_dir, recorder) -> None:
    browser = Browser()
    k = Kayitci(karantina="[karantina: güvenlik nedeniyle okunmadı]")
    gw, provider = make_gateway(
        [tool_response(("browser_snapshot", {})), tool_response((FINAL_TOOL, AOUT))], guard=k
    )
    _ajan(gw, rules_dir, browser)
    turlar = [c[0] for c in k.cagrilar]
    assert turlar[0] == "call" and "tool_call" in turlar and "tool_result" in turlar
    ikinci = json.dumps(provider.requests[1].messages, ensure_ascii=False)
    assert "karantina" in ikinci

    browser2 = Browser()
    gw2, _ = make_gateway(
        [tool_response(("browser_snapshot", {})), tool_response((FINAL_TOOL, AOUT))],
        guard=Kayitci(arac_engel="Araç güvenlik politikasıyla engellendi"),
    )
    _ajan(gw2, rules_dir, browser2)
    assert browser2.calls == []  # araç hiç çalışmadı
