"""Jira kişi görünen adı önbelleği (canlı duman 4 T-2/T-3).

- `jira_kisi_adi(project_id, account_id, gorunen_ad, guncelleme)`: Jira accountId → `displayName`.
  Yalnız gösterim (PO onaycıları / PO onaylayanı); yetki kararında kullanılmaz. OAuth kipinde
  core-api Jira'ya çıkamadığı için (token yalnız core-worker'da) worker PO turunda doldurur, API
  okur. `tp_app`: SELECT, INSERT, UPDATE, DELETE (Jira'da bulunamayan hesabın satırı silinir).

Downgrade tabloyu düşürür: veri yeniden üretilebilir önbellektir (sonraki PO turunda Jira'dan
yeniden çözülür); bayrak gerekmez.

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-13
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0061"
down_revision: str | None = "0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jira_kisi_adi",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("account_id", sa.String(128), nullable=False),
        sa.Column("gorunen_ad", sa.String(255), nullable=False),
        sa.Column(
            "guncelleme",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("project_id", "account_id", name="jira_kisi_adi_uq"),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON jira_kisi_adi TO tp_app")


def downgrade() -> None:
    op.drop_table("jira_kisi_adi")
