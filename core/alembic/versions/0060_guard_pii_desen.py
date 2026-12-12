"""AP'nin proje için onayladığı ek PII desenleri (Kurulum Zekâsı; §5.4-2).

- `guard_pii_desen`: Guard feed'indeki `policy.published` olaylarından, yalnız doğrulamayı geçen
  `{kind, pattern}` listesi (`desenler`), reddedilen desen sayısı, AP özeti (`ozet`) ve feed sırası.
  Her satır projenin o sürümdeki TAM kümesidir; geçerli olan projenin en son satırıdır. AP'ye giden
  yükün maskeleyicisi (`GuardClient`) buradan beslenir; LLM'e giden mesajlar etkilenmez.
- Append-only (`tp_app`: SELECT, INSERT); `(project_id, feed_seq)` tekil (feed tekrarı yok sayılır).

Downgrade tabloyu düşürür (veri kaybı: alınmış desen sürümleri; feed imleci ilerlediği için yeniden
gelmez) — yalnız `TP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` ile.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from tp_core.db.migrasyon_koruma import yikici_downgrade_izni

revision: str = "0060"
down_revision: str | None = "0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "guard_pii_desen",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(32), nullable=False),
        sa.Column(
            "desenler", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("reddedilen", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("ozet", sa.String(80), nullable=False),
        sa.Column("feed_seq", sa.String(64), nullable=False),
        sa.Column(
            "olusturma",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("project_id", "feed_seq", name="guard_pii_desen_feed_uq"),
    )
    op.create_index("guard_pii_desen_proje_ix", "guard_pii_desen", ["project_id", "olusturma"])
    op.execute("REVOKE ALL ON guard_pii_desen FROM tp_app")
    op.execute("GRANT SELECT, INSERT ON guard_pii_desen TO tp_app")


def downgrade() -> None:
    yikici_downgrade_izni(revision, "AP ek PII desen sürümleri (guard_pii_desen)")
    op.drop_index("guard_pii_desen_proje_ix", table_name="guard_pii_desen")
    op.drop_table("guard_pii_desen")
