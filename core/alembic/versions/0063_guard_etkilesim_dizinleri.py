"""Asistan etkileşimi ve AP inceleme sonucu aramaları için dizinler (e2e 2026-12-26 review tur 1,
veri/SRE VS-14, VS-15).

- `guard_outbox_kaynak_ix (project_id, tur, kaynak_id)`: teslim durumu (`etkilesim.
  gonderim_durumlari`), `derin_dustu` ve sohbet silme (`silme_yaz`; silme satırı tekrar önleme)
  aramaları outbox'ı proje + tür önekiyle taramaz.
- `guard_outbox_etkilesim_ix (project_id, tur, (meta->>'etkilesim_id'))` kısmi ifade dizini:
  otomatik derin cevabın satırı üst mesajın etkileşim kimliğini `meta.etkilesim_id`'de taşır (K2,
  KR-3); teslim durumu ve silme bu kimlikle arar. Yalnız alanı olan satırlar dizinlenir.
- `audit_event_inceleme_istegi_ix (project_id, (ozet->>'feedback_id'))` kısmi ifade dizini:
  `guard.mirror` her `review.resolved` olayında TP'nin açtığı inceleme isteğini
  (`guard.inceleme_istegi`) `feedback_id` ile arar.

Yalnız dizin ekler; tablolar ve izinler değişmez. Downgrade dizinleri siler.

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0063"
down_revision: str | None = "0062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("guard_outbox_kaynak_ix", "guard_outbox", ["project_id", "tur", "kaynak_id"])
    op.execute(
        "CREATE INDEX guard_outbox_etkilesim_ix ON guard_outbox "
        "(project_id, tur, (meta->>'etkilesim_id')) WHERE (meta->>'etkilesim_id') IS NOT NULL"
    )
    op.execute(
        "CREATE INDEX audit_event_inceleme_istegi_ix ON audit_event "
        "(project_id, (ozet->>'feedback_id')) WHERE eylem = 'guard.inceleme_istegi'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS audit_event_inceleme_istegi_ix")
    op.execute("DROP INDEX IF EXISTS guard_outbox_etkilesim_ix")
    op.drop_index("guard_outbox_kaynak_ix", table_name="guard_outbox")
