"""Agent Probe adaptörü (011 §4.5; ``AgentProbePort``).

Seçim ``TP_AGENT_PROBE``: ``tp`` (varsayılan; denetim ve asistan puanı Testing Probe geçidinde ayrı
model çağrısıyla, ajan ürünleri/testleri simülatörle) | ``sim`` (her şey deterministik simülatör;
model çağrısı yok) | ``http`` (gerçek Agent Probe servisi; bu sürümde yok, ayrılmıştır).

Yöntemler ayrı modüllerdedir ve ayrı şeritlerce yazılır:
- ``denetim.py``: ``audit_case_set`` (P9) — D şeridi.
- ``asistan.py``: ``score_message`` — A şeridi.
- ``sim.py``: ``list_products``, ``start_agent_test``, ``get_agent_test`` ve ``sim`` kipindeki
  deterministik denetim/puan — A şeridi.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal
from uuid import UUID

from tp_core.ports import (
    AgentProbePort,
    AgentProduct,
    AgentTestTicket,
    CaseSetAuditRequest,
    CaseSetAuditResult,
    GuardDecision,
    GuardEvent,
    GuardMirrorResult,
    GuardRequest,
    MessageScore,
)


class AgentProbeUnavailable(Exception):
    """Agent Probe'a erişilemiyor / kip desteklenmiyor (çağıran fail-closed davranır)."""


class TpAgentProbe:
    """Varsayılan (``tp``): kip proje bazında çözülür. Guard (§5.4), case denetimi (§5.4b) ve
    ajan testi (§5.4d) AP kuruluysa AP'ye; değilse Temel paket / yerleşik denetim. Ajan testinde
    sim yalnız geliştirici kipi, demo ve REPLAY'de."""

    name = "tp"

    def guard_check(self, istek: GuardRequest) -> GuardDecision:
        """Kip çözümü projeye göre (`tp`: Temel paket yerel T0a; `http`: AP; REPLAY'de `sim`)."""
        from tp_core.integrations.agent_probe.guard import motor

        return motor.guard_check(istek).karar

    def guard_mirror(self, olaylar: Sequence[GuardEvent]) -> GuardMirrorResult:
        from tp_core.integrations.agent_probe.guard import motor

        return motor.guard_mirror(olaylar)

    def audit_case_set(self, istek: CaseSetAuditRequest) -> CaseSetAuditResult:
        """`modes["tp.case_audit"]=on` ve AP kurulu → AP (`ap-eval-v1`); değilse ya da REPLAY'de
        yerleşik (dondurulmuş) denetim; AP erişilemezse yerleşiğe düşer (`tp_yedek`, §5.4b)."""
        from tp_core.integrations.agent_probe import denetim

        return denetim.audit_case_set_secimli(istek)

    def score_message(
        self, metin: str, yon: Literal["soru", "cevap"], baglam: Mapping[str, Any]
    ) -> MessageScore:
        from tp_core.integrations.agent_probe import asistan

        return asistan.score_message(metin, yon, baglam)

    def ajan_testi_kaynagi(self) -> str:
        """`ap` | `sim` | `yok` (§5.4d; `ajan_testi.kaynak`)."""
        from tp_core.integrations.agent_probe import ajan_testi

        return ajan_testi.kaynak()

    def list_products(self) -> list[AgentProduct]:
        from tp_core.integrations.agent_probe import ajan_testi, sim
        from tp_core.integrations.agent_probe.ap_kurulum import kurulum

        ap = kurulum()
        k = ajan_testi.kaynak(ap=ap)
        if k == "ap":
            return ajan_testi.urunler(ap)
        if k == "sim":
            return sim.list_products()
        return []

    def start_agent_test(
        self, urun_kodu: str, requirement_id: UUID, gereksinim: Mapping[str, Any]
    ) -> AgentTestTicket:
        from tp_core.integrations.agent_probe import ajan_testi, sim
        from tp_core.integrations.agent_probe.ap_kurulum import kurulum

        ap = kurulum()
        k = ajan_testi.kaynak(ap=ap)
        if k == "ap":
            return ajan_testi.baslat(ap, urun_kodu, requirement_id, gereksinim)
        if k == "sim":
            return sim.start_agent_test(urun_kodu, requirement_id, gereksinim)
        raise AgentProbeUnavailable(ajan_testi.GENISLETILEBILIR_METNI)

    def get_agent_test(self, talep_no: str) -> AgentTestTicket:
        from tp_core.integrations.agent_probe import ajan_testi, sim
        from tp_core.integrations.agent_probe.ap_kurulum import kurulum

        if ajan_testi.ap_bileti_mi(talep_no):
            ap = kurulum()
            if not ap.ap_kurulu:
                raise AgentProbeUnavailable("Agent Probe bu projede kurulu değil")
            return ajan_testi.sorgula(ap, talep_no, None)
        return sim.get_agent_test(talep_no)


def _default_factory() -> AgentProbePort:
    kip = (os.environ.get("TP_AGENT_PROBE") or "tp").strip().lower()
    if kip == "tp":
        return TpAgentProbe()
    if kip == "sim":
        from tp_core.integrations.agent_probe import sim

        return sim.SimAgentProbe()
    raise AgentProbeUnavailable(f"TP_AGENT_PROBE={kip!r} desteklenmiyor (tp | sim)")


_factory: Callable[[], AgentProbePort] = _default_factory


def set_agent_probe_factory(factory: Callable[[], AgentProbePort] | None) -> None:
    """Testler için (None → ``TP_AGENT_PROBE``)."""
    global _factory
    _factory = factory or _default_factory


def get_agent_probe() -> AgentProbePort:
    return _factory()
