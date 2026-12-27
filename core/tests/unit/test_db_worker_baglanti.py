"""B19 Ö2: worker bağlantılarında `lock_timeout` + TCP keepalive; kilit beklemesi süresiz olmaz ve
`LockNotAvailable` worker'ın DB hatası yolunda (DB_HATALARI → bekle, tekrar dene) ele alınır.
API/migrate/test motoru etkilenmez (süreç rolü yalnız worker açılışında kurulur)."""

from __future__ import annotations

import threading
import uuid

import psycopg
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from tp_core import db as tp_db
from tp_core import worker
from tp_core.workflow.jobs import claim, complete, enqueue


def test_varsayilan_motor_worker_ayari_tasimaz() -> None:
    assert tp_db.baglanti_argumanlari(worker=False) == {"connect_timeout": 3}
    assert tp_db._worker_baglantisi is False


def test_worker_baglanti_argumanlari(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TP_WORKER_LOCK_TIMEOUT_MS", raising=False)
    args = tp_db.baglanti_argumanlari(worker=True)
    assert args["options"] == "-c lock_timeout=30000"
    assert (args["keepalives"], args["keepalives_idle"]) == (1, 60)
    assert "statement_timeout" not in str(args)
    monkeypatch.setenv("TP_WORKER_LOCK_TIMEOUT_MS", "0")
    assert "options" not in tp_db.baglanti_argumanlari(worker=True)


def test_worker_baglantisi_kur_motoru_yeniden_kurar(db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_WORKER_LOCK_TIMEOUT_MS", "1500")
    monkeypatch.setattr(tp_db, "_worker_baglantisi", False)
    try:
        tp_db.worker_baglantisi_kur()
        with tp_db.get_engine().connect() as c:
            assert c.execute(text("SHOW lock_timeout")).scalar_one() == "1500ms"
            assert c.execute(text("SHOW statement_timeout")).scalar_one() == "0"
    finally:
        tp_db.get_engine().dispose()
        tp_db.get_engine.cache_clear()


def test_kilitli_satirda_complete_beklemez_db_hatasi_yolunda(
    db, engine: Engine, proje: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_WORKER_LOCK_TIMEOUT_MS", "200")
    with engine.begin() as c:
        tur = f"t.kilit.{uuid.uuid4().hex[:6]}"
        jid = enqueue(c, tur)
        assert claim(c, "w", [tur]).id == jid  # running, kilitleyen = w
    wengine = create_engine(db.app_url, connect_args=tp_db.baglanti_argumanlari(worker=True))
    try:
        with engine.connect() as tutan:
            tx = tutan.begin()
            tutan.execute(text("SELECT 1 FROM job WHERE id = :i FOR UPDATE"), {"i": jid})
            with pytest.raises(OperationalError) as hata, wengine.begin() as c:
                complete(c, jid, "w")
            tx.rollback()
        assert isinstance(hata.value.orig, psycopg.errors.LockNotAvailable)
        assert isinstance(hata.value, worker.DB_HATALARI)

        # Şerit döngüsü bu hatada çökmez: DB beklemesine girer ve dönmeye devam eder.
        dur = threading.Event()
        turlar: list[int] = []

        def adim() -> bool:
            turlar.append(1)
            if len(turlar) == 1:
                raise hata.value
            dur.set()
            return True

        assert worker._dongu(dur, 0.01, adim, "genel") == 0
        assert len(turlar) == 2
    finally:
        wengine.dispose()
