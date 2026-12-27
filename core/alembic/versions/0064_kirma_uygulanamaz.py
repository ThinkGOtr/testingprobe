"""Kırarak doğrulama "uygulanamaz" (B22): `script_codegen.break_durum` kümesine `not_applicable`.

Testin doğruladığı uygulama alanına uygun mutasyon yoksa (ör. giriş testi, yalnız kampanya kırılması
varken) kırarak doğrulama yapılmaz ve test "zayıf" sayılmaz.

- `script_codegen_break_ck` → `break_durum IN ('failed', 'not_applicable', 'not_started', 'passed',
  'running', 'weak')`.

Downgrade yalnız `not_applicable` satırı yokken çalışır; aksi hâlde `RuntimeError` (satır silinmez,
ileri düzeltme gerekir).

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0064"
down_revision: str | None = "0063"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KISIT = "script_codegen_break_ck"
ESKI = ("failed", "not_started", "passed", "running", "weak")
YENI = (*ESKI, "not_applicable")


def _in(degerler: Sequence[str]) -> str:
    return "break_durum IN (" + ", ".join(f"'{d}'" for d in sorted(degerler)) + ")"


def upgrade() -> None:
    op.drop_constraint(KISIT, "script_codegen", type_="check")
    op.create_check_constraint(KISIT, "script_codegen", _in(YENI))


def downgrade() -> None:
    sayi = (
        op.get_bind()
        .execute(
            sa.text("SELECT count(*) FROM script_codegen WHERE break_durum = 'not_applicable'")
        )
        .scalar_one()
    )
    if sayi:
        raise RuntimeError(
            f"0064 geri alınamaz: script_codegen içinde {sayi} 'not_applicable' satırı var"
        )
    op.drop_constraint(KISIT, "script_codegen", type_="check")
    op.create_check_constraint(KISIT, "script_codegen", _in(ESKI))
