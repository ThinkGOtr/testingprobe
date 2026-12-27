"""B19 Ö2: worker bağlantılarında TCP keepalive; `lock_timeout` yalnız kuyruk yazımlarında
(`SET LOCAL`, `kuyruk_kilit_siniri`). Kilitli satırda kuyruk yazımı süresiz beklemez ve
`LockNotAvailable` worker'ın DB hatası yolunda ele alınır; işleyicilerin advisory/satır kilidi
beklemeleri bu sınırdan etkilenmez (oturum geneli `lock_timeout` yok)."""

from __future__ import annotations

import threading
import time
import uuid

import psycopg
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError

from tp_core import db as tp_db
from tp_core import worker
from tp_core.workflow.jobs import claim, complete, enqueue, kuyruk_kilit_siniri


def test_varsayilan_motor_worker_ayari_tasimaz() -> None:
    assert tp_db.baglanti_argumanlari(worker=False) == {"connect_timeout": 3}
    assert tp_db._worker_baglantisi is False


def test_worker_baglanti_argumanlari_yalniz_keepalive() -> None:
    args = tp_db.baglanti_argumanlari(worker=True)
    assert (args["keepalives"], args["keepalives_idle"]) == (1, 60)
    assert "options" not in args  # oturum geneli lock_timeout / statement_timeout yok


def test_worker_baglantisi_kur_oturum_geneli_sinir_yok(db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_WORKER_LOCK_TIMEOUT_MS", "1500")
    monkeypatch.setattr(tp_db, "_worker_baglantisi", False)
    try:
        tp_db.worker_baglantisi_kur()
        eng = tp_db.get_engine()
        with eng.begin() as c:
            assert c.execute(text("SHOW lock_timeout")).scalar_one() == "0"
            assert c.execute(text("SHOW statement_timeout")).scalar_one() == "0"
            kuyruk_kilit_siniri(c)
            assert c.execute(text("SHOW lock_timeout")).scalar_one() == "1500ms"
        with eng.begin() as c:  # SET LOCAL işlem dışına (havuzdaki bağlantıya) sızmaz
            assert c.execute(text("SHOW lock_timeout")).scalar_one() == "0"
    finally:
        tp_db.get_engine().dispose()
        tp_db.get_engine.cache_clear()


def test_advisory_kilit_beklemesi_sinirdan_etkilenmez(
    db, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TP_WORKER_LOCK_TIMEOUT_MS", "100")
    wengine = create_engine(db.app_url, connect_args=tp_db.baglanti_argumanlari(worker=True))
    sonuc: list[object] = []
    try:
        with engine.connect() as tutan:
            tx = tutan.begin()
            tutan.execute(text("SELECT pg_advisory_xact_lock(424242)"))

            def bekleyen() -> None:
                try:
                    with wengine.begin() as c:
                        c.execute(text("SELECT pg_advisory_xact_lock(424242)"))
                        sonuc.append("alindi")
                except Exception as exc:  # olmamalı
                    sonuc.append(exc)

            t = threading.Thread(target=bekleyen, daemon=True)
            t.start()
            time.sleep(0.5)  # sınırın (100 ms) 5 katı bekledi, hata yok
            assert sonuc == []
            tx.rollback()
            t.join(timeout=5)
        assert sonuc == ["alindi"]
    finally:
        wengine.dispose()


def test_kilitli_satirda_kuyruk_yazimi_beklemez_db_hatasi_yolunda(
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
                kuyruk_kilit_siniri(c)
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
