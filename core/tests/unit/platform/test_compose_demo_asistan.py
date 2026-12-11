"""demo-app bayi asistanı — compose sözleşmesi.

demo-app-api model API'sine yalnızca kendine ait, internal olmayan demo-egress-net üzerinden çıkar;
data-net / demo-net internal kalır, başka servis bu ağa girmez, host portu açılmaz. Asistan
değişkenleri boş varsayılanla geçer (anahtar yoksa asistan kapalı); ANTHROPIC_* adları
demo-app-api'ye verilmez (security-check 6).
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
COMPOSE = REPO / "docker-compose.yml"


@pytest.fixture(scope="module")
def compose() -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(COMPOSE.read_text())


def test_cikis_agi_yalniz_demo_app_api(compose: dict) -> None:
    ag = compose["networks"]
    s = compose["services"]
    assert not (ag["demo-egress-net"] or {}).get("internal")
    assert ag["data-net"]["internal"] is True and ag["demo-net"]["internal"] is True
    assert sorted(s["demo-app-api"]["networks"]) == ["data-net", "demo-egress-net", "demo-net"]
    kullananlar = [ad for ad, svc in s.items() if "demo-egress-net" in (svc.get("networks") or [])]
    assert kullananlar == ["demo-app-api"]
    assert "ports" not in s["demo-app-api"]


def test_asistan_degiskenleri_bos_varsayilanla(compose: dict) -> None:
    env = compose["services"]["demo-app-api"]["environment"]
    assert env["DEMOAPP_ASISTAN_API_KEY"] == "${DEMOAPP_ASISTAN_API_KEY:-}"
    assert env["DEMOAPP_ASISTAN_WORKSPACE_ID"] == "${DEMOAPP_ASISTAN_WORKSPACE_ID:-}"
    assert env["DEMOAPP_ASISTAN_SERVIS_TOKEN"] == "${DEMOAPP_ASISTAN_SERVIS_TOKEN:-}"
    assert env["DEMOAPP_ASISTAN_SERVIS_BAYI"] == "${DEMOAPP_ASISTAN_SERVIS_BAYI:-apbayi}"
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_WORKSPACE_ID"} & set(env)


def test_asistan_anahtari_baska_serviste_yok(compose: dict) -> None:
    for ad, svc in compose["services"].items():
        if ad == "demo-app-api":
            continue
        env = svc.get("environment") or {}
        metin = str(env)
        assert "DEMOAPP_ASISTAN_API_KEY" not in metin, ad
