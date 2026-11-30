"""ap-eval-v1 tüketici testi (kod-tur1 mimar Ö13, AP-S şeridi): TP istemcisinin `/v1/agent-tests`
ve `/v1/eval/case-audit` çağrıları vendored sözleşmeyle (şema + OpenAPI) birebir uyumlu.

Gövdeler TP'nin gerçek eşleme kodundan (`ajan_testi.baslat`, `denetim._ap_istegi`) üretilir ve
JSON şemasının `$defs` tanımlarıyla doğrulanır; yanıtlar şemaya uygun örneklerle kurulur.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import pytest
import yaml

import tp_core.vendor.ap_contracts as apc
from tp_core.integrations.agent_probe import ajan_testi, denetim
from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.ports import CaseSetAuditRequest

SOZ = Path(apc.__file__).resolve().parent / "contracts"
SEMA = json.loads((SOZ / "ap-eval-v1.schema.json").read_text())
OPENAPI = yaml.safe_load((SOZ / "ap-eval-v1.openapi.yaml").read_text())
PID = "abcdef012345"
AP = ApKurulum(pid=PID, state="shadow", onay=True, ap_url="https://ap.test", org_id="0123456789ab")
TICKET = "APT-01JF8Q0000000000000000ABCD"


def _dogrula(tanim: str, veri: Any) -> None:
    sema = {**SEMA, "$ref": f"#/$defs/{tanim}"}
    jsonschema.Draft202012Validator(sema).validate(veri)


def _istemci(handler) -> ist.HttpAgentProbe:
    return ist.HttpAgentProbe(token=lambda a: "t", transport=httpx.MockTransport(handler))


def _bilet(ref: dict[str, Any], durum: str = "queued") -> dict[str, Any]:
    b = {
        "ticket_id": TICKET,
        "ai_system_id": "bayi-bot",
        "requirement_ref": ref,
        "durum": durum,
        "simulasyon": False,
    }
    _dogrula("AgentTestTicket", b)
    return b


def test_openapi_yollari_ve_yontemleri() -> None:
    yollar = OPENAPI["paths"]
    assert "post" in yollar["/v1/agent-tests"]
    assert "get" in yollar["/v1/agent-tests/{ticket_id}"]
    assert "post" in yollar["/v1/eval/case-audit"]
    desen = next(
        p["schema"]["pattern"]
        for p in yollar["/v1/agent-tests/{ticket_id}"]["get"]["parameters"]
        if p.get("name") == "ticket_id"
    )
    assert desen == ist._BILET.pattern
    assert set(yollar["/v1/agent-tests"]["post"]["responses"]) >= {"200", "202"}


def test_ajan_testi_olustur_govdesi_semaya_uyar(monkeypatch: pytest.MonkeyPatch) -> None:
    gorulen: list[httpx.Request] = []

    def h(req: httpx.Request) -> httpx.Response:
        gorulen.append(req)
        govde = json.loads(req.content)
        return httpx.Response(202, json=_bilet(govde["requirement_ref"]))

    ist.istemci_ayarla(_istemci(h))
    try:
        rid = uuid.uuid4()
        t = ajan_testi.baslat(
            AP, "bayi-bot", rid, {"jira_key": "TPD-12", "content_hash": "a" * 64, "locale": "tr"}
        )
    finally:
        ist.istemci_ayarla(None)
    req = gorulen[0]
    assert (req.method, req.url.path) == ("POST", "/v1/agent-tests")
    assert req.headers["x-aiprobe-project"] == PID
    _dogrula("AgentTestCreateRequest", json.loads(req.content))
    assert t.talep_no == TICKET and t.requirement_id == rid and t.durum == "queued"


def test_ajan_testi_sorgu_yolu_ve_bilet_deseni() -> None:
    gorulen: list[str] = []

    def h(req: httpx.Request) -> httpx.Response:
        gorulen.append(req.url.path)
        return httpx.Response(
            200,
            json={
                **_bilet({"key": "TPD-12", "id": str(uuid.uuid4())}, "passed"),
                "sonuc": {"overall": 91, "pass_rate": 0.9, "cases": 10},
            },
        )

    c = _istemci(h)
    t = c.agent_test_get(AP, TICKET)
    assert gorulen == [f"/v1/agent-tests/{TICKET}"] and t.durum == "passed"
    with pytest.raises(ValueError):
        c.agent_test_get(AP, "../guard/check")
    assert len(gorulen) == 1  # desene uymayan kimlikle istek gönderilmez


def test_ajan_testi_sozlesme_disi_istek_ap_ye_gitmez() -> None:
    c = _istemci(lambda r: pytest.fail("istek gönderilmemeliydi"))
    ist.istemci_ayarla(c)
    try:
        with pytest.raises(ajan_testi.AjanTestiKullanilamaz):
            ajan_testi.baslat(AP, "Bayi Bot!", uuid.uuid4(), {"jira_key": "TPD-1"})
    finally:
        ist.istemci_ayarla(None)


def test_ajan_testi_yabanci_bilet_reddedilir() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json=_bilet({"key": "XYZ-9"}))

    ist.istemci_ayarla(_istemci(h))
    try:
        with pytest.raises(ajan_testi.AjanTestiKullanilamaz):
            ajan_testi.baslat(
                AP, "bayi-bot", uuid.uuid4(), {"jira_key": "TPD-12", "content_hash": "b" * 64}
            )
    finally:
        ist.istemci_ayarla(None)


def test_case_audit_govdesi_ve_yaniti_semaya_uyar() -> None:
    istek = CaseSetAuditRequest(
        requirement_id=uuid.uuid4(),
        requirement_key="TPD-4",
        set_hash="sha256-abcdef01",
        requirement_block="<untrusted>story</untrusted>",
        generated_set={"cases": [{"no": 1, "baslik": "Giriş"}], "ozet": {"toplam": 1}},
        policies=["Gerçek kişisel veri kullanılmaz"],
        allowed_hosts=["demo.test"],
    )
    yanit = {
        "decision": "KABUL",
        "decision_rationale": "Tamam.",
        "talep_no": "APC-01JF8Q0000000000000000ABCD",
        "dims": {"kapsam": 80},
    }
    _dogrula("CaseAuditResult", yanit)
    gorulen: list[httpx.Request] = []

    def h(req: httpx.Request) -> httpx.Response:
        gorulen.append(req)
        return httpx.Response(200, json=yanit)

    sonuc = _istemci(h).case_audit(AP, denetim._ap_istegi(istek))
    req = gorulen[0]
    assert (req.method, req.url.path) == ("POST", "/v1/eval/case-audit")
    _dogrula("CaseAuditRequest", json.loads(req.content))
    assert sonuc.decision == "KABUL" and sonuc.talep_no.startswith("APC-")


def test_sozlesme_disi_yanit_sozlesme_hatasi() -> None:
    c = _istemci(lambda r: httpx.Response(200, json={"decision": "OK"}))
    with pytest.raises(ist.ApSozlesmeHatasi):
        c.agent_test_get(AP, TICKET)


def test_eval_tabani_eval_endpoint_kokunden() -> None:
    gorulen: list[str] = []

    def h(req: httpx.Request) -> httpx.Response:
        gorulen.append(str(req.url))
        return httpx.Response(200, json=_bilet({"key": "TPD-1"}))

    ap = ApKurulum(
        pid=PID,
        state="shadow",
        onay=True,
        ap_url="https://ap.test",
        eval_url="https://eval.ap.test",
        org_id="0123456789ab",
    )
    _istemci(h).agent_test_get(ap, TICKET)
    assert gorulen == [f"https://eval.ap.test/v1/agent-tests/{TICKET}"]
