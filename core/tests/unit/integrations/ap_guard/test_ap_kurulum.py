"""AP kurulum görünümü (K/H adaptörü): legacy env anahtarları ve Home `installs.ap` bloğu."""

from __future__ import annotations

import json

import pytest

from tp_core.integrations.agent_probe import ap_kurulum as k


def _env(**kw: str) -> dict[str, str]:
    return {getattr(k, f"ANAHTAR_{a.upper()}"): v for a, v in kw.items()}


def test_onaysiz_proje_her_zaman_off() -> None:
    g = k.ayristir("p", _env(state="enforce", url="https://ap.example"))
    assert g.state == "off" and not g.guard_acik and g.kanal_modu("tp.assistant") == "off"


def test_bilinmeyen_state_off() -> None:
    g = k.ayristir("p", _env(state="tam", onay="true", url="https://ap"))
    assert g.state == "off"


@pytest.mark.parametrize(
    ("state", "modes", "sistem", "beklenen"),
    [
        ("shadow", {}, "tp.assistant", "shadow"),
        ("enforce", {}, "tp.assistant", "enforce"),
        (
            "enforce_partial",
            {"tp.requirement_review": "enforce"},
            "tp.requirement_review",
            "enforce",
        ),
        ("enforce_partial", {"tp.requirement_review": "enforce"}, "tp.assistant", "shadow"),
        ("enforce", {"tp.assistant": "shadow"}, "tp.assistant", "shadow"),
    ],
)
def test_kanal_modu(state: str, modes: dict, sistem: str, beklenen: str) -> None:
    g = k.ayristir(
        "p", _env(state=state, onay="1", url="https://ap/", modes=json.dumps(modes)), "abcdef012345"
    )
    assert g.guard_acik and g.ap_url == "https://ap"
    assert g.kanal_modu(sistem) == beklenen


def test_case_audit_modu() -> None:
    g = k.ayristir("p", _env(onay="1", url="https://ap", modes='{"tp.case_audit": "on"}'))
    assert g.case_audit_ap and g.state == "off"


def test_bozuk_json_yok_sayilir() -> None:
    g = k.ayristir("p", _env(onay="1", url="https://ap", modes="{bozuk", ai_systems="[x"))
    assert g.modes == {} and g.ai_systems == ()


def _cfg(ap: dict | None, **ek: object) -> dict:
    ham: dict = {"org": {"oid": "0123456789ab"}, "project": {"pid": "abcdef012345"}}
    if ap is not None:
        ham["installs"] = {"ap": ap}
    ham.update(ek)
    return ham


def test_installs_blogu_okunur() -> None:
    g = k.installs_ayristir(
        "abcdef012345",
        _cfg(
            {
                "state": "enforce_partial",
                "modes": {"tp.assistant": "enforce", "tp.case_audit": "on"},
                "consent": True,
                "observed_state": "active",
                "guard_endpoint": "https://ap.example/v1/guard",
                "eval_endpoint": "https://ap.example/v1/eval",
            }
        ),
    )
    assert g is not None
    assert g.state == "enforce_partial" and g.org_id == "0123456789ab"
    assert g.ap_url == "https://ap.example" and g.eval_url == "https://ap.example"
    assert g.kanal_modu("tp.assistant") == "enforce" and g.case_audit_ap


def test_installs_onaysiz_ya_da_legacy_off() -> None:
    a = k.installs_ayristir(
        "p", _cfg({"state": "shadow", "consent": False, "guard_endpoint": "https://a/v1/guard"})
    )
    b = k.installs_ayristir("p", _cfg({"state": "on", "source": "legacy"}))
    assert a is not None and a.state == "off"
    assert b is not None and b.state == "off"


def test_https_olmayan_uc_yok_sayilir() -> None:
    g = k.installs_ayristir(
        "p", _cfg({"state": "shadow", "consent": True, "guard_endpoint": "http://kotu/v1/guard"})
    )
    assert g is not None and g.ap_url is None and not g.guard_acik


def test_installs_yoksa_none_ve_ai_systems_k_seridinden() -> None:
    assert k.installs_ayristir("p", _cfg(None)) is None
    g = k.installs_ayristir(
        "p",
        _cfg(
            None,
            installs={},
            project={
                "pid": "p",
                "ai_systems": [
                    {"id": "tp-assistant", "ad": "TP", "linked": True},
                    {"id": "bayi-bot", "ad": "Bayi"},
                ],
            },
        ),
    )
    assert g is not None and [s.id for s in g.ai_systems] == ["tp-assistant", "bayi-bot"]
    assert g.tp_assistant_bagli


def test_home_kaynagi_home_config_yoksa_env_e_duser(monkeypatch: pytest.MonkeyPatch) -> None:
    class Yedek:
        def oku(self, pid: str) -> k.ApKurulum:
            return k.ApKurulum(pid=pid, state="shadow", onay=True, ap_url="https://legacy")

    from tp_core.home_config import durum

    monkeypatch.setattr(durum, "etkin", lambda pid=None: None)
    assert k.HomeInstallsKaynagi(Yedek()).oku("p").ap_url == "https://legacy"


def test_kurulum_okuma_hatasi_off() -> None:
    class Bozuk:
        def oku(self, pid: str) -> k.ApKurulum:
            raise RuntimeError("x")

    k.kaynak_ayarla(Bozuk())
    try:
        assert k.kurulum("p").state == "off"
    finally:
        k.kaynak_ayarla(None)
