"""Asistan denetim kaydına AP Guard kararının kimliği (v4.1 §5.4, §4A.5).

`asistan_denetim.ap_check_id`: Koruma modunda tp-gecit ile paralel yapılan AP `guard_check`'in
`APG-…` kimliği. Etkileşim kaydı (`interactions:ingest`) bu kimliği `check_ids` olarak taşır;
AP etkileşim skorlamasında güvenlik katmanını yeniden çalıştırmaz.

Revision ID: 0055
Revises: 0054
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tp_core.db.migrasyon_koruma import yikici_downgrade_izni

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("asistan_denetim", sa.Column("ap_check_id", sa.Text(), nullable=True))


def downgrade() -> None:
    yikici_downgrade_izni(revision, "asistan_denetim.ap_check_id")
    op.drop_column("asistan_denetim", "ap_check_id")
