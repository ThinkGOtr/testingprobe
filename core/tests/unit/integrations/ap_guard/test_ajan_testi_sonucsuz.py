"""AP-S: ajan testi `inconclusive` (pass_rate null) "kaldı" değildir; `requirement_unavailable`
kullanıcıya anlaşılır metinle döner. case-audit politikaları 1.2'de ≤2000 karakter."""

from __future__ import annotations

import uuid

from tp_core.integrations.agent_probe import ajan_testi as at
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.vendor.ap_contracts import evaluation as ev


def _bilet(durum: str, sonuc: dict | None) -> ev.AgentTestTicket:
    return ev.AgentTestTicket.model_validate(
        {
            "ticket_id": "APT-01JF8Q0000000000000000ABCD",
            "ai_system_id": "bayi-bot",
            "requirement_ref": {"key": "TPD-12"},
            "durum": durum,
            "sonuc": sonuc,
            "simulasyon": False,
        }
    )


def test_inconclusive_kaldi_sayilmaz() -> None:
    t = at._bilet(_bilet("error", {"error": "inconclusive", "cases": 6}), uuid.uuid4())
    assert t.durum == "error" and t.sonuc["sonucsuz"] is True
    assert "kalan" not in t.sonuc and "gecen" not in t.sonuc
    assert t.ozet.startswith("Sonuçsuz")


def test_requirement_unavailable_anlasilir_metin() -> None:
    t = at._bilet(_bilet("error", {"error": "requirement_unavailable"}), uuid.uuid4())
    assert "case" in t.ozet and "denetim" in t.ozet and not t.sonuc.get("sonucsuz")


def test_gecme_orani_varken_sayilar_turetilir() -> None:
    t = at._bilet(_bilet("failed", {"cases": 10, "pass_rate": 0.7}), uuid.uuid4())
    assert (t.sonuc["toplam"], t.sonuc["gecen"], t.sonuc["kalan"]) == (10, 7, 3)


def test_case_audit_zaman_asimi_ve_uzun_politika() -> None:
    assert ist.CASE_AUDIT_ZAMAN_ASIMI_S >= 600
    alan = ev.CaseAuditRequest.model_fields["policies"]
    assert alan is not None
    ev.CaseAuditRequest.model_validate(
        {
            "requirement_ref": {"key": "TPD-12"},
            "set_hash": "sha256:" + "a" * 64,
            "requirement_block": "x",
            "case_set": {"cases": []},
            "policies": ["p" * 1500],
        }
    )
