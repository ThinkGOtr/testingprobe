"""Guard outbox ve sessiz denetim olayları için dizinler (kod review tur 1: mimar Ö9, TP E2/E3).

- `guard_outbox_tur_ix (project_id, tur, olusturma)`: silme kuyruğu ayrı ve önceliklidir; silme dışı
  türlerin bekleyen/eskime taramaları son `TARAMA_PENCERESI_GUN` günle sınırlıdır. Böylece
  `guard.mirror` turu outbox'ın bütün geçmişini taramaz.
- `audit_event_guard_sessiz_ix (project_id, id)` kısmi dizini: `agent_probe.guard_dusus`,
  `agent_probe.silme_atlandi`, `agent_probe.silme_birikti` olaylarının "son kayıt" okuması
  (durum değişiminde bir kez yazma; dedupe).

Yalnız dizin ekler; tablolar append-only kalır (`tp_app`: SELECT, INSERT). Downgrade dizinleri siler.

Revision ID: 0057
Revises: 0056
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0057"
down_revision: str | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("guard_outbox_tur_ix", "guard_outbox", ["project_id", "tur", "olusturma"])
    op.execute(
        "CREATE INDEX audit_event_guard_sessiz_ix ON audit_event (project_id, eylem, id) "
        "WHERE eylem IN ('agent_probe.guard_dusus', 'agent_probe.silme_atlandi', "
        "'agent_probe.silme_birikti')"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS audit_event_guard_sessiz_ix")
    op.drop_index("guard_outbox_tur_ix", table_name="guard_outbox")
