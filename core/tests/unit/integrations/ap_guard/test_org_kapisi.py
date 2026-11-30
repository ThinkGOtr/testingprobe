"""CONTRACT v1.7 org kaydı kapısı (aiprobe-auth-py 0.2.5 eşdeğeri; product_code="tp")."""

from __future__ import annotations

import pytest

from tp_core.auth import aiprobe
from tp_core.config import get_settings


@pytest.fixture
def ortam(monkeypatch: pytest.MonkeyPatch):
    def kur(gate: str = "env", orgs: str = "cci") -> None:
        monkeypatch.setenv("TP_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:1/x")
        monkeypatch.setenv("TP_SESSION_SECRET", "s" * 40)
        monkeypatch.setenv("AIPROBE_ORG_GATE", gate)
        monkeypatch.setenv("AIPROBE_ALLOWED_ORGS", orgs)
        get_settings.cache_clear()

    yield kur
    get_settings.cache_clear()


def test_gecis_kipi_env_ve_kayit(ortam) -> None:
    ortam()
    assert aiprobe.izinli_org("cci")  # kaydı yok: env listesi karar verir
    assert not aiprobe.izinli_org("baska")
    assert aiprobe.izinli_org("cci", "active", ("ap", "tp"))
    assert aiprobe.izinli_org("cci", "active", None)  # alan yok: geçişte kısıtsız
    assert not aiprobe.izinli_org("cci", "active", ("ap",))
    assert not aiprobe.izinli_org("cci", "suspended", ("tp",))
    assert not aiprobe.izinli_org("baska", "active", ("tp",))  # VE: env listesi de gerekir


def test_record_kipi_yalniz_kayit(ortam) -> None:
    ortam(gate="record", orgs="")
    assert aiprobe.izinli_org("cci", "active", ("tp",))
    assert not aiprobe.izinli_org("cci")
    assert not aiprobe.izinli_org("cci", "active", None)
    assert not aiprobe.izinli_org("cci", "active", ("ap",))
