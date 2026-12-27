"""Migrasyon 0063 (e2e tur 1, VS-14/VS-15): guard_outbox etkileşim ve audit inceleme isteği
dizinleri; planlayıcı teslim durumu sorgusunda ifade dizinini kullanabilir; downgrade siler."""

from __future__ import annotations

import psycopg
import pytest

from .conftest import PgServer, run_alembic
from .test_migrations import _sil, _yeni_bos_db

DIZINLER = {"guard_outbox_kaynak_ix", "guard_outbox_etkilesim_ix", "audit_event_inceleme_istegi_ix"}


def _dizinler(dsn: str) -> set[str]:
    with psycopg.connect(dsn, autocommit=True) as c:
        return {
            str(r[0])
            for r in c.execute(
                "SELECT indexname FROM pg_indexes WHERE indexname = ANY(%s)", (list(DIZINLER),)
            ).fetchall()
        }


def test_0063_dizinler(pg: PgServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_HOME_PROJECT", "test-a")
    ad, owner, dsn = _yeni_bos_db(pg, "head")
    try:
        assert _dizinler(dsn) == DIZINLER
        with psycopg.connect(dsn, autocommit=True) as c:
            c.execute("SET enable_seqscan = off")
            plan = "\n".join(
                str(r[0])
                for r in c.execute(
                    "EXPLAIN SELECT 1 FROM guard_outbox o WHERE o.project_id = 'test-a' "
                    "AND o.tur = 'interaction' AND o.meta->>'etkilesim_id' = ANY(%s)",
                    (["x"],),
                ).fetchall()
            )
        assert "guard_outbox_etkilesim_ix" in plan, plan
        run_alembic(owner, "0062", "downgrade")
        assert _dizinler(dsn) == set()
        run_alembic(owner, "head")
        assert _dizinler(dsn) == DIZINLER
    finally:
        _sil(pg, ad)
