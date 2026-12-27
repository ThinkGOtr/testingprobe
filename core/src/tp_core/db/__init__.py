import os
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, text

from tp_core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        # API'de eşzamanlı senkron uçlar anyio thread havuzunda (40) koşar; 5+10 bağlantı kısa bir
        # yenileme dalgasında bile tükenebiliyordu (2026-11-26). İki süreç (api, worker) × 30 = 60
        # < Postgres max_connections (100).
        pool_size=10,
        max_overflow=20,
        connect_args=baglanti_argumanlari(),
    )


# Süreç rolü: core-worker açılışta `worker_baglantisi_kur()` çağırır (API, migrate, testler
# etkilenmez). Worker bağlantılarında satır/advisory kilidi süresiz beklenmez (`lock_timeout`) ve
# sessizce kopan TCP bağlantısı libpq keepalive ile fark edilir (B19: complete/fail/nabız
# UPDATE'leri kilitli satırda süresiz bekleyip genel şeridi asılı bırakabiliyordu).
# `statement_timeout` bilerek yok: meşru uzun sorguları kırardı.
_worker_baglantisi = False


def worker_lock_timeout_ms() -> int:
    """`TP_WORKER_LOCK_TIMEOUT_MS` (varsayılan 30000; 0 → sınırsız)."""
    try:
        deger = int(float(os.environ.get("TP_WORKER_LOCK_TIMEOUT_MS", "30000")))
    except ValueError:
        return 30000
    return max(deger, 0)


def baglanti_argumanlari(worker: bool | None = None) -> dict[str, Any]:
    """psycopg `connect_args`; worker sürecinde kilit zaman aşımı + TCP keepalive eklenir."""
    args: dict[str, Any] = {"connect_timeout": 3}
    if not (_worker_baglantisi if worker is None else worker):
        return args
    args.update(keepalives=1, keepalives_idle=60, keepalives_interval=10, keepalives_count=6)
    if (ms := worker_lock_timeout_ms()) > 0:
        args["options"] = f"-c lock_timeout={ms}"
    return args


def worker_baglantisi_kur() -> None:
    """Bu süreci worker olarak işaretler; motor bir sonraki `get_engine()`'de yeniden kurulur."""
    global _worker_baglantisi
    _worker_baglantisi = True
    get_engine.cache_clear()


def ping(sql: str = "SELECT 1") -> None:
    with get_engine().connect() as conn:
        conn.execute(text(sql))
