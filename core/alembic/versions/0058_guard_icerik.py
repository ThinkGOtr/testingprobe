"""Guard içerik aynası (kod review tur 2: TP Ö9, mimar Y-Ö3).

- `guard_icerik`: AP'ye ASENKRON gidecek, kaynak tablosunda tam hâli tutulmayan içeriğin **maskeli**
  geçici kopyası (gözlemde araç sonucunun tam gövdesi — `tool_call.sonuc_ozeti` 500 karakterle
  kırpılıdır —, gözlemdeki codegen çıktısı ve gereksinim girdisi). Outbox yine referans tutar
  (`kaynak_tablo='guard_icerik'`); gövde 32 KB segmentlere bölünmüş, toplam ≤224 KB, maskeli
  (`GuardClient` maskesi + sınırlı sır temizliği) yazılır. Satır outbox sonucu yazılınca ya da
  `ESKIME_GUN + 1` gün sonra `guard.mirror` turunda **silinir**: bu tablo append-only DEĞİLDİR
  (`tp_app`: SELECT, INSERT, DELETE; UPDATE yok).
- `guard_outbox_kaynak_ck`: `guard_icerik` eklenir.

Downgrade geçici içerik tablosunu düşürür (veri kaybı: gönderilmemiş ayna içeriği) — yalnız
`TP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` ile.

Revision ID: 0058
Revises: 0057
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from tp_core.db.migrasyon_koruma import yikici_downgrade_izni

revision: str = "0058"
down_revision: str | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_KAYNAK_ESKI = "('ai_call', 'asistan_mesaj', 'guard_karar', 'tool_call')"
_KAYNAK_YENI = "('ai_call', 'asistan_mesaj', 'guard_icerik', 'guard_karar', 'tool_call')"


def upgrade() -> None:
    op.create_table(
        "guard_icerik",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column(
            "segmentler", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "korelasyon", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "olusturma",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("guard_icerik_proje_ix", "guard_icerik", ["project_id", "olusturma"])
    op.execute("REVOKE ALL ON guard_icerik FROM tp_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON guard_icerik TO tp_app")
    op.execute("ALTER TABLE guard_outbox DROP CONSTRAINT guard_outbox_kaynak_ck")
    op.execute(
        "ALTER TABLE guard_outbox ADD CONSTRAINT guard_outbox_kaynak_ck "
        f"CHECK (kaynak_tablo IN {_KAYNAK_YENI})"
    )


def downgrade() -> None:
    yikici_downgrade_izni(revision, "gönderilmemiş Guard içerik aynası (guard_icerik)")
    op.execute("ALTER TABLE guard_outbox DROP CONSTRAINT guard_outbox_kaynak_ck")
    op.execute(
        "ALTER TABLE guard_outbox ADD CONSTRAINT guard_outbox_kaynak_ck "
        f"CHECK (kaynak_tablo IN {_KAYNAK_ESKI}) NOT VALID"
    )
    op.drop_index("guard_icerik_proje_ix", table_name="guard_icerik")
    op.drop_table("guard_icerik")
