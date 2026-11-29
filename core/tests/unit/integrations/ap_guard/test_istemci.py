"""`http` adaptörü: başlıklar, hata sınıfları, devre kesici."""

from __future__ import annotations

import httpx
import pytest

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.vendor.ap_contracts import guard as wire

AP = ApKurulum(
    pid="abcdef012345", state="shadow", onay=True, ap_url="https://ap.test", org_id="0123456789ab"
)
YANIT = {
    "check_id": "APG-01JF8Q0000000000000000ABCD",
    "decision": "warn",
    "mode": "shadow",
    "policy_version": "p-3",
    "detector_bundle": "d-2026.11.3",
    "tiers_run": ["t0"],
    "degraded": False,
}
ISTEK = wire.GuardCheckRequest(
    system="tp.requirement_review",
    channel="input",
    segments=[wire.Segment(id="s", trust="untrusted", text="x")],
)


def _istemci(handler, saat=lambda: 0.0):
    return ist.HttpAgentProbe(
        token=lambda aud: f"tok-{aud}", transport=httpx.MockTransport(handler), saat=saat
    )


def test_basarili_cagri_ve_basliklar() -> None:
    gorulen = {}

    def h(req: httpx.Request) -> httpx.Response:
        gorulen.update(req.headers)
        gorulen["url"] = str(req.url)
        return httpx.Response(200, json=YANIT)

    r = _istemci(h).check(AP, ISTEK)
    assert r.decision == "warn" and r.short_id == "0000ABCD"
    assert gorulen["url"] == "https://ap.test/v1/guard/check"
    assert gorulen["authorization"] == "Bearer tok-agent-probe"
    assert gorulen["x-aiprobe-project"] == AP.pid and gorulen["x-aiprobe-org"] == AP.org_id


@pytest.mark.parametrize(
    ("durum", "kod", "hata"),
    [
        (401, "invalid_caller", ist.ApYapilandirmaHatasi),
        (403, "cross_org", ist.ApYapilandirmaHatasi),
        (403, "consent_missing", ist.ApYarisi),
        (403, "not_installed", ist.ApYarisi),
        (503, "unavailable", ist.ApErisilemez),
        (429, "rate_limited", ist.ApErisilemez),
    ],
)
def test_hata_siniflari(durum: int, kod: str, hata: type) -> None:
    c = _istemci(lambda req: httpx.Response(durum, json={"error": kod}))
    with pytest.raises(hata):
        c.check(AP, ISTEK)


def test_zaman_asimi_erisilemez() -> None:
    def h(req):
        raise httpx.ReadTimeout("t")

    with pytest.raises(ist.ApErisilemez):
        _istemci(h).check(AP, ISTEK)


def test_sozlesme_disi_yanit() -> None:
    with pytest.raises(ist.ApSozlesmeHatasi):
        _istemci(lambda r: httpx.Response(200, json={"decision": "allow"})).check(AP, ISTEK)


def test_devre_kesici_uc_hatadan_sonra_60_sn() -> None:
    zaman = [0.0]
    sayac = [0]

    def h(req):
        sayac[0] += 1
        return httpx.Response(500)

    c = _istemci(h, saat=lambda: zaman[0])
    for _ in range(3):
        with pytest.raises(ist.ApErisilemez):
            c.check(AP, ISTEK)
    with pytest.raises(ist.ApErisilemez, match="devre"):
        c.check(AP, ISTEK)
    assert sayac[0] == 3
    zaman[0] = 61.0
    with pytest.raises(ist.ApErisilemez):
        c.check(AP, ISTEK)
    assert sayac[0] == 4


def test_eksik_org_yapilandirma_hatasi() -> None:
    c = _istemci(lambda r: httpx.Response(200, json=YANIT))
    with pytest.raises(ist.ApYapilandirmaHatasi):
        c.check(ApKurulum(pid="abcdef012345", onay=True, ap_url="https://a"), ISTEK)


def test_toplu_olay_tek_proje() -> None:
    from datetime import UTC, datetime

    c = _istemci(lambda r: httpx.Response(200, json={"accepted": 1, "duplicates": 0}))
    olay = wire.GuardEvent(
        event_id="evt-00000001",
        project_id="bbbbbbbbbbbb",
        occurred_at=datetime.now(UTC),
        system="tp.case_review",
        channel="output",
        segments=[wire.Segment(id="s", trust="untrusted", text="x")],
    )
    with pytest.raises(ValueError, match="tek projeye"):
        c.events(AP, [olay])
