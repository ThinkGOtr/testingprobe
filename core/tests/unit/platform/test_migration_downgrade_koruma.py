"""SRE-Ö12: 0053–0056 ve 0058–0060 downgrade'leri veri siler; bayraksız reddedilir. 0053 dolu
append-only Guard tablolarını ikinci onay (`TP_ALLOW_AUDIT_LOSS=1`) olmadan düşürmez."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from unittest import mock

import psycopg
import pytest

from tp_core.db.migrasyon_koruma import DENETIM_BAYRAK, YIKICI_BAYRAK

from .conftest import PgServer, run_alembic
from .test_migrations import _sil, _yeni_bos_db

SURUMLER = Path(__file__).resolve().parents[3] / "alembic" / "versions"
DOSYALAR = (
    "0053_ap_guard.py",
    "0054_ap_entegrasyon.py",
    "0055_asistan_ap_check.py",
    "0056_oturum_ctx_seed.py",
    "0058_guard_icerik.py",
    "0059_kisi_silme_mezar.py",
    "0060_guard_pii_desen.py",
)


def _yukle(dosya: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_mig_{dosya[:4]}", SURUMLER / dosya)
    assert spec and spec.loader
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


@pytest.mark.parametrize("dosya", DOSYALAR)
def test_bayraksiz_downgrade_reddedilir_ve_semaya_dokunmaz(
    dosya: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(YIKICI_BAYRAK, raising=False)
    modul = _yukle(dosya)
    with mock.patch.object(modul, "op") as op, pytest.raises(RuntimeError, match=YIKICI_BAYRAK):
        modul.downgrade()
    assert op.mock_calls == []


@pytest.mark.parametrize("deger", ["", "0", "true", "yes"])
def test_1_disindaki_degerler_izin_vermez(deger: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(YIKICI_BAYRAK, deger)
    modul = _yukle("0056_oturum_ctx_seed.py")
    with mock.patch.object(modul, "op"), pytest.raises(RuntimeError):
        modul.downgrade()


def test_0053_dolu_denetim_tablosu_ikinci_onaysiz_dusurulmez(
    pg: PgServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_HOME_PROJECT", "test-a")
    monkeypatch.delenv(DENETIM_BAYRAK, raising=False)
    ad, owner, dsn = _yeni_bos_db(pg, "0053")
    try:
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute("INSERT INTO guard_feed_imlec (project_id, imlec) VALUES ('test-a', 'x')")
        with pytest.raises(RuntimeError, match="guard_feed_imlec"):
            run_alembic(owner, "0052", "downgrade")
        with psycopg.connect(dsn, autocommit=True) as c:
            assert c.execute("SELECT count(*) FROM guard_feed_imlec").fetchone() == (1,)
        monkeypatch.setenv(DENETIM_BAYRAK, "1")
        run_alembic(owner, "0052", "downgrade")
        with psycopg.connect(dsn, autocommit=True) as c:
            assert c.execute("SELECT to_regclass('guard_karar')").fetchone() == (None,)
    finally:
        _sil(pg, ad)
