from functools import lru_cache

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
        connect_args={"connect_timeout": 3},
    )


def ping(sql: str = "SELECT 1") -> None:
    with get_engine().connect() as conn:
        conn.execute(text(sql))
