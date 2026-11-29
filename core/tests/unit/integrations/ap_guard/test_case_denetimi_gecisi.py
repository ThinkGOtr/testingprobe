"""Case denetimi AP'ye geçiş (v4.1 §5.4b, K12/S3): kip çözümü, eşleme, `tp_yedek`."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from tp_core.integrations.agent_probe import TpAgentProbe, denetim
from tp_core.integrations.agent_probe import ap_kurulum as k
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.integrations.agent_probe.guard import kip
from tp_core.ports import CaseSetAuditRequest, CaseSetAuditResult

PID = "abcdef012345"
ACIK = k.ApKurulum(
    pid=PID,
    onay=True,
    ap_url="https://ap.test",
    org_id="0123456789ab",
    modes={"tp.case_audit": "on"},
)
YANIT = {
    "decision": "DÜZELTME_GEREKLİ",
    "decision_rationale": "Negatif senaryo eksik.",
    "findings": [{"case_no": 2, "kural": "eksik_negatif"}],
    "missing_scenarios": ["Geçersiz kampanya kodu"],
    "talep_no": "APC-01JF8Q0000000000000000ABCD",
    "dims": {"kapsam": 71},
}


def _istek(anahtar: str = "TPD-4") -> CaseSetAuditRequest:
    return CaseSetAuditRequest(
        requirement_id=uuid.uuid4(),
        requirement_key=anahtar,
        set_hash="sha256-abcdef01",
        requirement_block="<untrusted>story</untrusted>",
        generated_set={"cases": [{"no": 1, "baslik": "Giriş"}], "ozet": {"toplam": 1}},
        policies=["Gerçek kişisel veri kullanılmaz"],
        allowed_hosts=["demo.test"],
    )


@pytest.fixture
def ortam(monkeypatch: pytest.MonkeyPatch):
    gorulen: list[dict] = []
    monkeypatch.setattr(kip, "model_kipi", lambda: "live")
    monkeypatch.setattr(denetim, "_audit_kaydi", lambda *a, **kw: None)
    monkeypatch.setattr(
        denetim,
        "audit_case_set",
        lambda istek: CaseSetAuditResult(
            decision="KABUL", decision_rationale="yerleşik", talep_no="AP-2026-X", kaynak="tp-gecit"
        ),
    )

    def kur(gorunum: k.ApKurulum, handler=None) -> list[dict]:
        k.kaynak_ayarla(k.SabitApKurulumKaynagi({PID: gorunum}))

        def h(req: httpx.Request) -> httpx.Response:
            gorulen.append({"yol": req.url.path, "govde": json.loads(req.content)})
            return httpx.Response(200, json=YANIT)

        ist.istemci_ayarla(
            ist.HttpAgentProbe(token=lambda a: "t", transport=httpx.MockTransport(handler or h))
        )
        return gorulen

    from tp_core.proje.baglam import proje_icinde

    with proje_icinde(PID):
        yield kur
    ist.istemci_ayarla(None)
    k.kaynak_ayarla(None)


def test_ap_acik_ap_karari_eslenir(ortam) -> None:
    gorulen = ortam(ACIK)
    s = TpAgentProbe().audit_case_set(_istek())
    assert s.kaynak == "agent-probe" and s.denetim_kaynagi == "ap"
    assert s.decision == "DÜZELTME_GEREKLİ" and s.talep_no.startswith("APC-")
    assert s.missing_scenarios == ["Geçersiz kampanya kodu"]
    g = gorulen[0]
    assert g["yol"] == "/v1/eval/case-audit"
    assert g["govde"]["requirement_ref"]["key"] == "TPD-4"
    assert g["govde"]["case_set"]["cases"][0]["no"] == 1
    assert g["govde"]["case_set"]["ozet"] == {"toplam": 1}
    assert g["govde"]["allowed_hosts"] == ["demo.test"]


@pytest.mark.parametrize(
    "gorunum",
    [
        k.ApKurulum(pid=PID),
        k.ApKurulum(pid=PID, onay=True, ap_url="https://ap.test", org_id="0123456789ab"),
    ],
)
def test_mod_kapali_ya_da_ap_yok_yerlesik(ortam, gorunum) -> None:
    gorulen = ortam(gorunum)
    s = TpAgentProbe().audit_case_set(_istek())
    assert s.denetim_kaynagi == "tp" and s.kaynak == "tp-gecit" and gorulen == []


def test_replay_her_zaman_yerlesik(ortam, monkeypatch: pytest.MonkeyPatch) -> None:
    gorulen = ortam(ACIK)
    monkeypatch.setattr(kip, "model_kipi", lambda: "replay")
    assert TpAgentProbe().audit_case_set(_istek()).denetim_kaynagi == "tp" and gorulen == []


def test_serbest_metin_yerlesik(ortam) -> None:
    gorulen = ortam(ACIK)
    s = TpAgentProbe().audit_case_set(_istek(str(uuid.uuid4())))
    assert s.denetim_kaynagi == "tp" and gorulen == []


@pytest.mark.parametrize(
    "yanit",
    [
        httpx.Response(503),
        httpx.Response(401, json={"error": "invalid_caller"}),
        httpx.Response(200, json={"decision": "KABUL"}),
    ],
)
def test_ap_hatasi_tp_yedek(ortam, yanit) -> None:
    ortam(ACIK, handler=lambda r: yanit)
    s = TpAgentProbe().audit_case_set(_istek())
    assert s.denetim_kaynagi == "tp_yedek" and s.kaynak == "tp-gecit" and s.decision == "KABUL"
