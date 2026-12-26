"""B1: core-api (anahtarsız, `auto`) model kipini core-worker'ın açılış bildiriminden okur."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from tp_core.audit import append_audit
from tp_core.gateway import kip
from tp_core.proje import KURULUM


@pytest.fixture(autouse=True)
def _temiz(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TP_MODEL_MODE", "auto")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TP_BAGLANTI_TOKENI", raising=False)
    monkeypatch.delenv("TP_MODEL_KIPI_ONBELLEK_S", raising=False)
    kip.onbellegi_temizle()
    yield
    kip.onbellegi_temizle()


def _bildirim(engine: Engine, mod: str, pid: str = KURULUM) -> None:
    with engine.begin() as conn:
        append_audit(
            conn, "system", kip.WORKER_KIP_EYLEMI, "core-worker",
            {"ayar": "auto", "mod": mod, "anahtar_var": mod == "live"}, project_id=pid,
        )  # fmt: skip


def _sorgu_sayaci(monkeypatch: pytest.MonkeyPatch, sonuc: dict | None) -> list[str | None]:
    cagrilar: list[str | None] = []

    def sahte(pid: str | None) -> dict | None:
        cagrilar.append(pid)
        return sonuc

    monkeypatch.setattr(kip, "_bildirim_sorgula", sahte)
    return cagrilar


# ------------------------------------------------------------ süreç kendisi çözer


@pytest.mark.parametrize(
    ("env", "beklenen"),
    [
        ({"TP_MODEL_MODE": "replay", "ANTHROPIC_API_KEY": "sk-test"}, "replay"),
        ({"TP_MODEL_MODE": "live"}, "live"),
        ({"TP_MODEL_MODE": "record", "ANTHROPIC_API_KEY": "sk-test"}, "record"),
        ({"ANTHROPIC_API_KEY": "sk-test"}, "live"),  # worker: anahtar bu süreçte
        ({"TP_BAGLANTI_TOKENI": "1"}, "replay"),  # yetkili süreç anahtarsız: gerçekten replay
    ],
)
def test_surec_kendisi_cozer_bildirime_bakmaz(monkeypatch, env, beklenen) -> None:
    cagrilar = _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert kip.uretim_kipi() == beklenen
    assert cagrilar == []


# ------------------------------------------------------------ core-api: bildirimden


def test_api_worker_live_bildirimini_okur(engine: Engine) -> None:
    _bildirim(engine, "live")
    assert kip.uretim_kipi() == "live"


def test_api_worker_replay_bildirimini_okur(engine: Engine) -> None:
    _bildirim(engine, "replay")
    assert kip.uretim_kipi() == "replay"


def test_api_en_yeni_bildirim_gecerli(engine: Engine) -> None:
    _bildirim(engine, "replay")
    _bildirim(engine, "live")
    assert kip.uretim_kipi() == "live"


def test_api_bildirim_yoksa_bilinmiyor(engine: Engine) -> None:
    assert kip.uretim_kipi() is None


def test_api_gecersiz_bildirim_bilinmiyor(engine: Engine) -> None:
    _bildirim(engine, "auto")
    assert kip.uretim_kipi() is None


def test_api_proje_baglaminda_kurulum_bildirimi_gecerli(engine: Engine) -> None:
    from tp_core.proje import proje_icinde, varsayilan_pid

    _bildirim(engine, "live")
    with proje_icinde(varsayilan_pid()):
        assert kip.uretim_kipi() == "live"


def test_db_hatasi_none_ve_onbellege_alinmaz(monkeypatch: pytest.MonkeyPatch) -> None:
    sayac = {"n": 0}

    def patlar(pid: str | None) -> dict | None:
        sayac["n"] += 1
        raise RuntimeError("db kapalı")

    monkeypatch.setattr(kip, "_bildirim_sorgula", patlar)
    assert kip.uretim_kipi() is None
    assert kip.uretim_kipi() is None
    assert sayac["n"] == 2


def test_onbellek_ikinci_cagri_dbye_gitmez(monkeypatch: pytest.MonkeyPatch) -> None:
    cagrilar = _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    assert kip.uretim_kipi() == "live"
    assert kip.uretim_kipi() == "live"
    assert len(cagrilar) == 1


def test_onbellek_kapali(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_MODEL_KIPI_ONBELLEK_S", "0")
    cagrilar = _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    kip.uretim_kipi()
    kip.uretim_kipi()
    assert len(cagrilar) == 2


def test_onbellek_suresi_dolunca_yeniden_okur(monkeypatch: pytest.MonkeyPatch) -> None:
    cagrilar = _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    saat = {"t": 1000.0}
    monkeypatch.setattr(kip.time, "monotonic", lambda: saat["t"])
    kip.uretim_kipi()
    saat["t"] += 31
    kip.uretim_kipi()
    assert len(cagrilar) == 2


def test_anahtar_degeri_disari_sizmaz(monkeypatch: pytest.MonkeyPatch, caplog) -> None:
    """Uyarı logları istisnanın yalnız türünü yazar (mesajda bağlantı dizesi olabilir)."""

    def patlar(pid: str | None) -> dict | None:
        raise RuntimeError("postgresql://u:GIZLI@h/db")

    monkeypatch.setattr(kip, "_bildirim_sorgula", patlar)
    with caplog.at_level("WARNING"):
        assert kip.uretim_kipi() is None
    assert "GIZLI" not in caplog.text


# ------------------------------------------------------------ kardeş çağıranlar


def test_guard_ve_ap_kaynagi_apide_live_gorur(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.integrations.agent_probe.guard import kip as guard_kip

    _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    assert guard_kip.model_kipi() == "live"


def test_guard_bilinmeyen_kipte_sime_dusmez(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.integrations.agent_probe.guard import kip as guard_kip

    _sorgu_sayaci(monkeypatch, None)
    assert guard_kip.model_kipi() is None
    assert guard_kip.guard_kipi("varsayilan", gateway_mode=None, ap=_ap(guard=True)) == "http"


def test_testveri_model_kipi(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.features.cases import testdata

    _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    assert testdata.model_kipi() == "live"


def _ap(*, guard: bool):
    class _Ap:
        guard_acik = guard

    return _Ap()
