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


def test_guard_kipi_bildirimden_sime_dusmez(engine: Engine) -> None:
    """Güvenlik (B1 tur 2): paylaşılan DB'ye bağlanan başka bir worker "replay" yazsa da core-api
    MCP Guard'ı `sim`'e düşmez; Guard yalnız sürecin kendi çözdüğü kipi kullanır."""
    from tp_core.integrations.agent_probe.guard import kip as guard_kip

    _bildirim(engine, "replay")
    assert guard_kip.model_kipi() == "replay"  # bilgi/UX kararları bildirimi görür
    assert guard_kip.guard_model_kipi() is None  # koruma kararı görmez
    gm = guard_kip.guard_model_kipi()
    assert guard_kip.guard_kipi("varsayilan", gateway_mode=gm, ap=_ap(guard=True)) == "http"


def test_guard_kipi_acik_replayde_sim(monkeypatch: pytest.MonkeyPatch) -> None:
    """REPLAY provası (`TP_MODEL_MODE=replay` iki süreçte de açık): Guard bugünkü gibi `sim`."""
    from tp_core.integrations.agent_probe.guard import kip as guard_kip

    monkeypatch.setenv("TP_MODEL_MODE", "replay")
    gm = guard_kip.guard_model_kipi()
    assert gm == "replay"
    assert guard_kip.guard_kipi("varsayilan", gateway_mode=gm, ap=_ap(guard=True)) == "sim"


def test_mcp_guard_bildirimden_etkilenmez(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.integrations.agent_probe.guard import mcp

    _bildirim(engine, "replay")
    gorulen: list[str | None] = []

    def guard_kipi(pid, *, gateway_mode=None, ap=None):
        gorulen.append(gateway_mode)
        return "tp"

    monkeypatch.setattr(mcp, "guard_kipi", guard_kipi)
    monkeypatch.setattr(mcp, "kurulum", lambda pid: _ap(guard=True))
    from tp_core.proje import proje_icinde, varsayilan_pid

    with proje_icinde(varsayilan_pid()):
        assert mcp.submit_guard([], {}) is None
    assert gorulen == [None]


def test_ajan_testi_kaynagi_apide_canli_bildirimle_sim_degil(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B1: AP kurulu değil + demo değil + worker `live` → `yok` (eskiden API'de hep `sim`)."""
    from tp_core.integrations.agent_probe import ajan_testi

    monkeypatch.delenv("TP_AGENT_PROBE", raising=False)
    monkeypatch.delenv("TP_DEMO_MODE", raising=False)
    kurulu_degil = type("Ap", (), {"ap_kurulu": False})()
    _bildirim(engine, "live")
    assert ajan_testi.kaynak(ap=kurulu_degil) == "yok"
    kip.onbellegi_temizle()
    _bildirim(engine, "replay")
    assert ajan_testi.kaynak(ap=kurulu_degil) == "sim"


# ------------------------------------------------------------ proje başına bildirim (E1)


def test_projenin_kendi_bildirimi_yeni_kurulum_kaydina_ezilmez(engine: Engine) -> None:
    from tp_core.proje import proje_icinde

    _bildirim(engine, "live", pid="test-a")
    _bildirim(engine, "replay")  # daha yeni kurulum geneli kayıt (eski sürüm)
    with proje_icinde("test-a"):
        assert kip.uretim_kipi() == "live"  # en yeni değil, projenin kendi kaydı
    with proje_icinde("test-b"):
        assert kip.uretim_kipi() == "replay"  # kendi kaydı yok: kurulum geneli


def test_projenin_bildirimi_yoksa_kurulum_kaydina_duser(engine: Engine) -> None:
    from tp_core.proje import proje_icinde

    _bildirim(engine, "live")
    with proje_icinde("test-b"):
        assert kip.uretim_kipi() == "live"


def test_worker_acilisi_proje_basina_yazar(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """E1: açılış kancası her projede koşar; anahtarlı proje `live`, anahtarsız proje `replay`
    yazar ve birbirini ezmez (eskiden ikisi de `_kurulum`'a yazıyor, son koşan kazanıyordu)."""
    from sqlalchemy import text

    from tp_core.features.demo import service as demo_service
    from tp_core.proje import proje_icinde

    monkeypatch.setenv("TP_BAGLANTI_TOKENI", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    with proje_icinde("test-a"), engine.begin() as conn:
        demo_service.model_durumunu_kaydet(conn)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with proje_icinde("test-b"), engine.begin() as conn:
        demo_service.model_durumunu_kaydet(conn)
    with engine.connect() as c:
        satirlar = c.execute(
            text("SELECT project_id, ozet->>'mod' FROM audit_event WHERE eylem = :e ORDER BY id"),
            {"e": kip.WORKER_KIP_EYLEMI},
        ).all()
    assert [tuple(r) for r in satirlar] == [("test-a", "live"), ("test-b", "replay")]
    monkeypatch.delenv("TP_BAGLANTI_TOKENI")  # core-api
    with proje_icinde("test-a"):
        assert kip.uretim_kipi() == "live"
    with proje_icinde("test-b"):
        assert kip.uretim_kipi() == "replay"


def test_onbellek_suresi_ust_sinirli(monkeypatch: pytest.MonkeyPatch) -> None:
    for deger, beklenen in (
        ("inf", 30.0),
        ("nan", 30.0),
        ("9999", 300.0),
        ("-5", 0.0),
        ("x", 30.0),
    ):
        monkeypatch.setenv("TP_MODEL_KIPI_ONBELLEK_S", deger)
        assert kip._onbellek_suresi() == beklenen, deger


def test_testveri_model_kipi(monkeypatch: pytest.MonkeyPatch) -> None:
    from tp_core.features.cases import testdata

    _sorgu_sayaci(monkeypatch, {"mod": "live", "zaman": "x"})
    assert testdata.model_kipi() == "live"


def _ap(*, guard: bool):
    class _Ap:
        guard_acik = guard

    return _Ap()


# ------------------------------------------------------------ periyodik yeniden doğrulama


def test_periyodik_yenileme_calisma_ani_anahtar_degisikligini_yansitir(
    engine: Engine, iki_proje, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ö-a (tur 3): anahtar Home'dan çalışma anında eklenince açılış bildirimi bayat kalmaz;
    worker'ın periyodik turu proje başına yeniden doğrular (değişmediyse yazmaz)."""
    from sqlalchemy import text

    from tp_core.features.demo import service as demo_service
    from tp_core.proje import proje_icinde

    monkeypatch.setenv("TP_BAGLANTI_TOKENI", "1")
    assert demo_service.model_durumlarini_yenile() >= 2  # anahtarsız: projeler replay
    demo_service.model_durumlarini_yenile()  # değişmedi → yeni satır yok
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")  # varsayılan projeye (test-a) anahtar
    demo_service.model_durumlarini_yenile()
    with engine.connect() as c:
        satirlar = c.execute(
            text(
                "SELECT project_id, ozet->>'mod' FROM audit_event WHERE eylem = :e "
                "AND project_id IN ('test-a', 'test-b') ORDER BY id"
            ),
            {"e": kip.WORKER_KIP_EYLEMI},
        ).all()
    assert sorted(tuple(r) for r in satirlar) == sorted(
        [("test-a", "replay"), ("test-b", "replay"), ("test-a", "live")]
    )
    monkeypatch.delenv("TP_BAGLANTI_TOKENI")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with proje_icinde("test-a"):
        assert kip.uretim_kipi() == "live"
    with proje_icinde("test-b"):
        assert kip.uretim_kipi() == "replay"


def test_worker_yenileme_araligi(monkeypatch: pytest.MonkeyPatch) -> None:
    import tp_core.worker as worker

    for deger, beklenen in (
        ("inf", 300.0),
        ("nan", 300.0),
        ("-1", 300.0),
        ("0", 0.0),
        ("60", 60.0),
    ):
        monkeypatch.setenv("TP_MODEL_KIPI_YENILEME_S", deger)
        assert worker.model_kipi_yenileme_araligi() == beklenen, deger
    cagri = {"n": 0}
    monkeypatch.setattr(
        "tp_core.features.demo.service.model_durumlarini_yenile",
        lambda: cagri.__setitem__("n", cagri["n"] + 1) or 0,
    )
    monkeypatch.setenv("TP_MODEL_KIPI_YENILEME_S", "60")
    monkeypatch.setattr(worker, "_son_model_kipi", worker.time.monotonic() - 61)
    worker._model_kipi_yenile_gerekirse()
    worker._model_kipi_yenile_gerekirse()  # aralık dolmadı
    assert cagri["n"] == 1
    monkeypatch.setenv("TP_MODEL_KIPI_YENILEME_S", "0")
    monkeypatch.setattr(worker, "_son_model_kipi", 0.0)
    worker._model_kipi_yenile_gerekirse()  # kapalı
    assert cagri["n"] == 1


def test_worker_yenileme_hatasi_turu_dusurmez(monkeypatch: pytest.MonkeyPatch) -> None:
    import tp_core.worker as worker

    def patlar() -> int:
        raise RuntimeError("beklenmeyen")

    monkeypatch.setattr("tp_core.features.demo.service.model_durumlarini_yenile", patlar)
    monkeypatch.setenv("TP_MODEL_KIPI_YENILEME_S", "60")
    monkeypatch.setattr(worker, "_son_model_kipi", worker.time.monotonic() - 61)
    worker._model_kipi_yenile_gerekirse()  # istisna yutulur, loglanır
    assert worker.time.monotonic() - worker._son_model_kipi < 5  # sıkı döngüde yeniden denenmez
