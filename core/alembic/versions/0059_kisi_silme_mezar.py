"""Kişi başvurusu mezar taşı (kod review tur 3: mimar Y3-Ö1, güvenlik T3-Ö2).

- `kisi_silme_mezar(request_id, app_user_id)`: Home kişi başvurusunun (KVKK md. 11) kimliği ↔
  silinen kişinin TP rol hesabı. `person-actors` / `person-delete` önce kimlik bağından, sonra bu
  tablodan okur: kimlik bağı kaldırıldıktan sonra da aynı başvurunun yeniden yürütmesi kişiyi
  bulur, açık sohbet kaldıkça `partial` döner ve AP'ye aynı takma adlar gider.
- Kişisel veri içermez (başvuru kimliği + takma kimlik olan hesap UUID'si). `tp_app`: SELECT,
  INSERT; UPDATE/DELETE yok (hesap satırı silinirse CASCADE).

Downgrade mezar taşlarını düşürür (yeniden yürütülen başvuru kişiyi bulamaz) — yalnız
`TP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` ile.

Revision ID: 0059
Revises: 0058
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from tp_core.db.migrasyon_koruma import yikici_downgrade_izni

revision: str = "0059"
down_revision: str | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "kisi_silme_mezar",
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column(
            "app_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "olusturma",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("request_id", "app_user_id"),
    )
    op.execute("REVOKE ALL ON kisi_silme_mezar FROM tp_app")
    op.execute("GRANT SELECT, INSERT ON kisi_silme_mezar TO tp_app")


def downgrade() -> None:
    yikici_downgrade_izni(revision, "kişi başvurusu mezar taşları (kisi_silme_mezar)")
    op.drop_table("kisi_silme_mezar")
