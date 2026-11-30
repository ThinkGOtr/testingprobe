"""Kod review tur 2: istemci devre kesicisi (Ö1), 409 policy_publishing (K1), `X-Aiprobe-Org`
(AP-1 hizalaması: AP TP çağıranını Home'dan oid'e bağlar)."""

from __future__ import annotations

import httpx
import pytest

from tp_core.integrations.agent_probe.ap_kurulum import ApKurulum, installs_ayristir
from tp_core.integrations.agent_probe.guard import istemci as ist
from tp_core.vendor.ap_contracts import evaluation as ev
from tp_core.vendor.ap_contracts import guard as wire

AP = ApKurulum(
    pid="abcdef012345", state="enforce", onay=True, ap_url="https://ap.test", org_id="0123456789ab"
)


def _istek(budget_ms: int | None) -> wire.GuardCheckRequest:
    return wire.GuardCheckRequest(
        system="tp.requirement_review",
        channel="input",
        segments=[wire.Segment(id="s", trust="untrusted", text="x")],
        budget_ms=budget_ms,
    )


def _istemci(handler):
    return ist.HttpAgentProbe(
        token=lambda aud: "tok", transport=httpx.MockTransport(handler), devre_acildi=lambda p: None
    )


def test_butceli_okuma_zaman_asimi_uc_kezde_devreyi_acar() -> None:
    """AP 20 sn gecikiyor (sözleşme: bütçe aşımında `200 + degraded`): korumada 3. zaman
    aşımından sonra AP'ye hiç çağrı yapılmaz (devre 60 sn)."""
    cagri = {"n": 0}

    def h(req):
        cagri["n"] += 1
        raise httpx.ReadTimeout("AP takıldı")

    c = _istemci(h)
    for _ in range(3):
        with pytest.raises(ist.ApErisilemez) as e:
            c.check(AP, _istek(15000))
        assert e.value.kod == "timeout"
    assert c.devre_acik(AP.pid)
    with pytest.raises(ist.ApErisilemez) as e:
        c.check(AP, _istek(15000))
    assert e.value.kod == "circuit_open"
    assert cagri["n"] == 3


def test_cagiran_sozlesmeden_kisa_beklerse_zaman_asimi_devre_saymaz() -> None:
    c = _istemci(lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("t")))
    for _ in range(4):
        with pytest.raises(ist.ApErisilemez):
            c.check(AP, _istek(1200), zaman_asimi_s=0.5)  # sözleşme ≈1,5 sn
    assert not c.devre_acik(AP.pid)


def test_butcesiz_cagrida_bes_yavaslik_devreyi_acar() -> None:
    c = _istemci(lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("t")))
    for _ in range(ist.YAVAS_ESIGI - 1):
        with pytest.raises(ist.ApErisilemez):
            c.feed(AP, None)
    assert not c.devre_acik(AP.pid)
    with pytest.raises(ist.ApErisilemez):
        c.feed(AP, None)
    assert c.devre_acik(AP.pid)


def test_basari_sayaclari_sifirlar() -> None:
    yanitlar = iter([httpx.ReadTimeout("t"), httpx.ReadTimeout("t"), None, httpx.ReadTimeout("t")])

    def h(req):
        y = next(yanitlar)
        if y is not None:
            raise y
        return httpx.Response(200, json={"events": [], "next_cursor": "c-1", "has_more": False})

    c = _istemci(h)
    for _ in range(2):
        with pytest.raises(ist.ApErisilemez):
            c.check(AP, _istek(15000))
    c.feed(AP, None)
    with pytest.raises(ist.ApErisilemez):
        c.check(AP, _istek(15000))
    assert not c.devre_acik(AP.pid)


def test_check_409_policy_publishing_erisilemez_ve_devre_saymaz() -> None:
    c = _istemci(lambda req: httpx.Response(409, json={"error": "policy_publishing"}))
    for _ in range(5):
        with pytest.raises(ist.ApErisilemez) as e:
            c.check(AP, _istek(15000))
        assert not isinstance(e.value, ist.ApYapilandirmaHatasi)
        assert e.value.kod == "policy_publishing"
    assert not c.devre_acik(AP.pid)


def test_events_409_kalici_istek_hatasi_kalir() -> None:
    from datetime import UTC, datetime

    c = _istemci(lambda req: httpx.Response(409, json={"error": "conflict"}))
    olay = wire.GuardEvent(
        event_id="e1e1e1e1e1",
        project_id=AP.pid,
        occurred_at=datetime.now(UTC),
        system="tp.triage",
        channel="output",
        segments=[wire.Segment(id="s", trust="untrusted", text="x")],
    )
    with pytest.raises(ist.ApKaliciIstekHatasi):
        c.events(AP, [olay])


def test_x_aiprobe_org_her_cagrida_home_oid() -> None:
    """Home kipinde `org_id` yalnız Home `org.oid`'dir (legacy env yok sayılır); Guard ve eval
    uçlarının hepsi aynı oid ve kaydın pid'ini başlıkta taşır (AP-1: çağıran SA → oid bağı)."""
    gorulen: list[tuple[str, str | None, str | None]] = []

    def h(req):
        gorulen.append(
            (req.url.path, req.headers.get("x-aiprobe-org"), req.headers.get("x-aiprobe-project"))
        )
        yol = req.url.path
        if yol == "/v1/guard/check":
            return httpx.Response(
                200,
                json={
                    "check_id": "APG-01JF8Q0000000000000000ABCD",
                    "decision": "allow",
                    "mode": "enforce",
                    "policy_version": "p-3",
                    "detector_bundle": "d-2026.11.3",
                    "tiers_run": ["t0"],
                    "degraded": False,
                },
            )
        if yol == "/v1/guard/feed":
            return httpx.Response(200, json={"events": [], "next_cursor": "c-1", "has_more": False})
        if yol.endswith("/score"):
            return httpx.Response(200, json={})
        if yol.endswith(":delete-content"):
            return httpx.Response(
                200, json={"deleted": ["abcdefgh12"], "already_deleted": [], "not_found": []}
            )
        return httpx.Response(200, json={"accepted": 1, "duplicates": 0, "rejected": []})

    cfg = {
        "org": {"oid": "fedcba987654"},
        "installs": {
            "ap": {
                "state": "enforce",
                "consent": True,
                "desired_state": "enabled",
                "observed_state": "active",
                "guard_endpoint": "https://ap.test/v1/guard",
                "eval_endpoint": "https://eval.ap.test/v1/eval",
                "modes": {},
            }
        },
    }
    yedek = ApKurulum(pid=AP.pid, org_id="eski-env-org")
    ap = installs_ayristir(AP.pid, cfg, None)
    assert ap is not None and ap.org_id == "fedcba987654"
    # Yedek (yalnız env kipi) Home oid'ini ezmez.
    assert installs_ayristir(AP.pid, cfg, yedek).org_id == "fedcba987654"  # type: ignore[union-attr]
    c = _istemci(h)
    c.check(ap, _istek(15000))
    c.feed(ap, None)
    c.score(ap, "abcdefgh12")
    c.interactions_delete_content(
        ap,
        ev.InteractionContentDeleteRequest(
            project_id=AP.pid, interaction_ids=["abcdefgh12"], reason="tp_conversation_deleted"
        ),
    )
    assert gorulen and all(o == "fedcba987654" and p == AP.pid for _, o, p in gorulen)


def test_org_yoksa_istek_gonderilmez() -> None:
    c = _istemci(lambda req: pytest.fail("istek gitmemeli"))
    with pytest.raises(ist.ApYapilandirmaHatasi) as e:
        c.check(ApKurulum(pid=AP.pid, ap_url="https://ap.test"), _istek(1000))
    assert e.value.kod == "org_missing"


def _jwt(email: str) -> str:
    import base64
    import json

    yuk = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"e30.{yuk}.imza"


def test_installs_tp_service_account_kucuk_harf_okunur() -> None:
    cfg = {
        "org": {"oid": "fedcba987654"},
        "installs": {
            "tp": {"service_account": " TP-fedcba987654-Run@Plat.iam.gserviceaccount.com "},
            "ap": {"state": "enforce", "consent": True, "guard_endpoint": "https://ap.test"},
        },
    }
    ap = installs_ayristir(AP.pid, cfg, None)
    assert ap is not None and ap.tp_sa == "tp-fedcba987654-run@plat.iam.gserviceaccount.com"


def test_sa_uyusmazligi_bir_kez_hata_logu(caplog: pytest.LogCaptureFixture) -> None:
    from dataclasses import replace

    tp_sa = "tp-0123456789ab-run@plat.iam.gserviceaccount.com"
    yanit = {
        "check_id": "APG-01JF8Q0000000000000000ABCD",
        "decision": "allow",
        "mode": "enforce",
        "policy_version": "p-3",
        "detector_bundle": "d-2026.11.3",
        "tiers_run": ["t0"],
        "degraded": False,
    }
    ap = replace(AP, tp_sa=tp_sa)
    for email, beklenen in ((tp_sa.upper(), 0), ("tp-vm-run@eski.iam.gserviceaccount.com", 1)):
        c = ist.HttpAgentProbe(
            token=lambda aud, e=email: _jwt(e),
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=yanit)),
        )
        caplog.clear()
        with caplog.at_level("ERROR"):
            c.check(ap, _istek(1000))
            c.check(ap, _istek(1000))
        assert sum("uyuşmuyor" in r.message for r in caplog.records) == beklenen
