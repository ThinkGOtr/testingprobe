"""B19: gelecek tarihli (`run_after`) iş saati gelince yeniden başlatma olmadan alınır; bir şerit
takılırsa sağlık kontrolü bunu görür ve bekçi süreci yeniden başlatır.

Canlı (2026-12-24..26): `ci.nightly` (run_after 23:00 UTC) saatinde alınmadı, ancak worker deploy
ile yeniden başlayınca alındı ve 3 saat sınırını aştığı için `gec_kaldi` diye atlandı. Kuyruk
sorgusu (`run_after <= now()`) planlama öncesi süreden bağımsızdır (aşağıdaki ilk test); genel
şerit takılsa bile asistan/uzun şeritleri canlılık dosyasını tazelediği için sağlık kontrolü yeşil
kalıyor, worker yeniden başlamıyordu.
"""

from __future__ import annotations

import threading
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from tp_core import worker
from tp_core.workflow import jobs
from tp_core.workflow.jobs import enqueue, job_handler


@pytest.fixture(autouse=True)
def _ortam(proje: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_WORKER_LIVENESS_FILE", str(tmp_path / "canli"))
    monkeypatch.setenv("TP_WORKER_STATE_FILE", str(tmp_path / "surec"))


def _satir(engine: Engine, job_id: uuid.UUID):
    with engine.connect() as c:
        return c.execute(
            text("SELECT durum, deneme, kilitleyen FROM job WHERE id = :i"), {"i": job_id}
        ).one()


def _bekle(kosul, sure: float = 10.0) -> bool:
    son = time.monotonic() + sure
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.02)
    return False


def test_gelecek_tarihli_is_saati_gelince_ayni_worker_tarafindan_alinir(engine: Engine) -> None:
    tur = f"t.gece.{uuid.uuid4().hex[:6]}"
    job_handler(tur, max_deneme=1, zaman_asimi_s=30, periyodik=True)(lambda _c: {"ok": True})
    dur = threading.Event()
    t = threading.Thread(target=lambda: worker.run(dur, aralik=0.05, uzun={"ci.run"}), daemon=True)
    try:
        with engine.begin() as c:
            ileri = c.execute(text("SELECT now() + interval '1.5 seconds'")).scalar_one()
            jid = enqueue(c, tur, {}, idempotency_key=f"{tur}:x", run_after=ileri)
        t.start()
        time.sleep(0.5)
        assert _satir(engine, jid).durum == "queued"  # saati gelmeden alınmaz
        assert _bekle(lambda: _satir(engine, jid).durum == "done")
        satir = _satir(engine, jid)
        assert satir.deneme == 1  # tek alım: yeniden başlatma/bırakma yok
        assert satir.kilitleyen == jobs.worker_id()
    finally:
        dur.set()
        t.join(timeout=10)
        jobs.REGISTRY.pop(tur, None)


def test_takilan_genel_serit_saglik_kontrolunde_gorunur_ve_bekci_cikar(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Genel şerit iş dışı bir beklemede asılı (ör. DB/kilit), uzun şerit dönmeye devam ediyor."""
    monkeypatch.setenv("TP_WORKER_BEKCI_S", "0.6")
    monkeypatch.setattr(worker, "CANLILIK_ESIGI_S", 0.3)
    serbest, dur = threading.Event(), threading.Event()
    cikislar: list[int] = []

    def takili_tur() -> bool:
        serbest.wait(15)
        return False

    def sahte_cikis(kod: int) -> None:
        cikislar.append(kod)
        dur.set()
        serbest.set()

    monkeypatch.setattr(worker, "tek_tur", takili_tur)
    monkeypatch.setattr(worker, "_bekci_cikis", sahte_cikis)
    uzun = f"t.uzun.{uuid.uuid4().hex[:6]}"
    sonuc: list[int] = []
    t = threading.Thread(
        target=lambda: sonuc.append(worker.run(dur, aralik=0.02, uzun={uzun})), daemon=True
    )
    t.start()
    try:
        assert _bekle(lambda: worker.takilan_seritler(0.3) != [])
        time.sleep(0.1)
        dosya = worker.canlilik_dosyasi()
        once = dosya.stat().st_mtime
        time.sleep(0.2)
        # uzun şerit dönüyor ama genel şerit sessiz: canlılık dosyası tazelenmez
        assert dosya.stat().st_mtime == once
        assert _bekle(lambda: cikislar == [worker.ZAMAN_ASIMI_CIKIS_KODU])
    finally:
        serbest.set()
        dur.set()
        t.join(timeout=10)
    assert worker.takilan_seritler(0) == []  # şerit kayıtları temizlendi


def test_uzun_suren_is_bekciyi_tetiklemez(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    """İş beklenirken yürütücü nabız verir: eşikten uzun süren meşru iş süreci düşürmez."""
    monkeypatch.setenv("TP_WORKER_BEKCI_S", "0.5")
    monkeypatch.setattr(jobs, "CANLILIK_ARALIGI_S", 0.05)
    cikislar: list[int] = []
    monkeypatch.setattr(worker, "_bekci_cikis", cikislar.append)
    tur = f"t.uzunis.{uuid.uuid4().hex[:6]}"
    job_handler(tur, max_deneme=1, zaman_asimi_s=30)(lambda _c: time.sleep(1.5))
    dur = threading.Event()
    t = threading.Thread(target=lambda: worker.run(dur, aralik=0.02, uzun={"ci.run"}), daemon=True)
    try:
        with engine.begin() as c:
            jid = enqueue(c, tur)
        t.start()
        assert _bekle(lambda: _satir(engine, jid).durum == "done")
    finally:
        dur.set()
        t.join(timeout=10)
        jobs.REGISTRY.pop(tur, None)
    assert cikislar == []
