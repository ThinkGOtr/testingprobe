"""Migrasyon 0062 (specs/015-manuel-case): `test_case_kanal_ck` `manuel`'i kabul eder; downgrade
`manuel` satırı yokken eski kümeye döner ve yeniden yükseltilebilir, satır varken reddedilir
(satır silinmez)."""

from __future__ import annotations

import psycopg
import pytest

from .conftest import PgServer, run_alembic
from .test_migrations import _sil, _yeni_bos_db

EV = "test-a"
KISIT = "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'test_case_kanal_ck'"


def _tanim(dsn: str) -> str:
    with psycopg.connect(dsn, autocommit=True) as c:
        row = c.execute(KISIT).fetchone()
        assert row is not None
        return str(row[0])


def _elle_case(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as c:
        satir = c.execute(
            "INSERT INTO requirement (project_id, kaynak, jira_key, baslik, kaynak_hash) "
            "VALUES (%s, 'jira', 'TPD-1', 'b', 'h') RETURNING id",
            (EV,),
        ).fetchone()
        assert satir is not None
        rid = satir[0]
        c.execute(
            "INSERT INTO test_case (id, project_id, requirement_id, sira_no, uretim_no, kanal, "
            "icerik, icerik_hash) VALUES (gen_random_uuid(), %s, %s, 1, 1, 'manuel', '{}', 'h')",
            (EV, rid),
        )


def test_0062_manuel_kanal(pg: PgServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TP_HOME_PROJECT", EV)
    ad, owner, dsn = _yeni_bos_db(pg, "head")
    try:
        assert "'manuel'" in _tanim(dsn)
        run_alembic(owner, "0061", "downgrade")
        tanim = _tanim(dsn)
        assert "'manuel'" not in tanim and "'ide'" in tanim and "'portal'" in tanim
        run_alembic(owner, "head")
        assert "'manuel'" in _tanim(dsn)
        _elle_case(dsn)
        with pytest.raises(Exception, match="0062 geri alınamaz"):
            run_alembic(owner, "0061", "downgrade")
        assert "'manuel'" in _tanim(dsn)  # kısıt ve satır yerinde
    finally:
        _sil(pg, ad)
