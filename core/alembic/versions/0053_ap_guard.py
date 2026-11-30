"""Agent Probe Guard tabloları (AP-URUNLESTIRME-ANALIZI v4.1 §5.4 "TP veri modeli").

Altı tablo; hepsi append-only (`tp_app`: yalnız SELECT, INSERT), proje kapsamlı:
`guard_karar`, `guard_istisna`, `guard_bulgu`, `guard_outbox`, `guard_gonderildi`,
`guard_feed_imlec`. Gereksinime yabancı anahtar yok (demo sıfırlaması append-only kayda
dokunmaz). `ai_call.ek.guard` için göç gerekmez (`ek` jsonb).

Downgrade tabloları düşürür: yalnız `TP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` ile; tablolarda satır varsa
ayrıca `TP_ALLOW_AUDIT_LOSS=1` gerekir (SRE-Ö12; üretimde ileri düzeltme).

Revision ID: 0053
Revises: 0052
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from tp_core.db.migrasyon_koruma import denetim_bos_olmali, yikici_downgrade_izni

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
TABLOLAR = (
    "guard_karar",
    "guard_istisna",
    "guard_bulgu",
    "guard_outbox",
    "guard_gonderildi",
    "guard_feed_imlec",
)


def _id() -> sa.Column:
    return sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _pid() -> sa.Column:
    return sa.Column("project_id", sa.String(64), nullable=False)


def _olusturma() -> sa.Column:
    return sa.Column(
        "olusturma", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def _in(kolon: str, degerler: Sequence[str], ad: str) -> sa.CheckConstraint:
    liste = ", ".join(f"'{d}'" for d in sorted(degerler))
    return sa.CheckConstraint(f"{kolon} IN ({liste})", name=ad)


def _jsonb(ad: str, bos: str) -> sa.Column:
    return sa.Column(ad, postgresql.JSONB(), nullable=False, server_default=sa.text(bos))


KAYNAK = ("ap", "sim", "tp-t0")


def upgrade() -> None:
    op.create_table(
        "guard_karar",
        _id(),
        _pid(),
        sa.Column("requirement_id", _UUID, nullable=True),
        sa.Column("kaynak_hash", sa.Text(), nullable=False),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("check_id", sa.Text(), nullable=True),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("policy_version", sa.Text(), nullable=True),
        sa.Column("kaynak", sa.Text(), nullable=False),
        _jsonb("bulgular", "'[]'::jsonb"),
        sa.Column("degraded", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        _olusturma(),
        _in(
            "decision",
            ("allow", "allow_quoted", "block", "denetlenmedi", "redact", "warn"),
            "guard_karar_decision_ck",
        ),
        _in("mode", ("enforce", "shadow", "sim", "tp"), "guard_karar_mode_ck"),
        _in("kaynak", KAYNAK, "guard_karar_kaynak_ck"),
    )
    op.create_index(
        "guard_karar_arama_ix",
        "guard_karar",
        ["project_id", "requirement_id", "kaynak_hash", "olusturma"],
    )
    op.create_index("guard_karar_check_ix", "guard_karar", ["check_id"])

    op.create_table(
        "guard_istisna",
        _id(),
        _pid(),
        sa.Column("exception_id", sa.Text(), nullable=False),
        sa.Column("check_id", sa.Text(), nullable=False),
        sa.Column("kaynak_hash", sa.Text(), nullable=False),
        sa.Column("olay", sa.Text(), nullable=False),
        sa.Column("veren", sa.Text(), nullable=True),
        sa.Column("gerekce", sa.Text(), nullable=True),
        sa.Column("son_gecerlilik", sa.DateTime(timezone=True), nullable=True),
        sa.Column("feed_seq", sa.Text(), nullable=True),
        _olusturma(),
        _in("olay", ("granted", "revoked"), "guard_istisna_olay_ck"),
        sa.UniqueConstraint("project_id", "exception_id", "olay", name="guard_istisna_olay_uq"),
    )
    op.create_index(
        "guard_istisna_hash_ix", "guard_istisna", ["project_id", "kaynak_hash", "olusturma"]
    )

    op.create_table(
        "guard_bulgu",
        _id(),
        _pid(),
        sa.Column("check_id", sa.Text(), nullable=True),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column("bulgu", sa.Text(), nullable=False),
        sa.Column("kaynak", sa.Text(), nullable=False),
        sa.Column("kaynak_hash", sa.Text(), nullable=True),
        sa.Column("workflow_id", _UUID, nullable=True),
        sa.Column("requirement_id", _UUID, nullable=True),
        _jsonb("korelasyon", "'{}'::jsonb"),
        sa.Column("feed_seq", sa.Text(), nullable=True),
        _olusturma(),
        _in("kaynak", KAYNAK, "guard_bulgu_kaynak_ck"),
    )
    op.create_index("guard_bulgu_is_ix", "guard_bulgu", ["project_id", "workflow_id", "olusturma"])
    op.create_index("guard_bulgu_check_ix", "guard_bulgu", ["check_id"])
    op.create_index(
        "guard_bulgu_feed_uq",
        "guard_bulgu",
        ["project_id", "feed_seq"],
        unique=True,
        postgresql_where=sa.text("feed_seq IS NOT NULL"),
    )

    op.create_table(
        "guard_outbox",
        _id(),
        _pid(),
        sa.Column("tur", sa.Text(), nullable=False),
        sa.Column("kaynak_tablo", sa.Text(), nullable=False),
        sa.Column("kaynak_id", _UUID, nullable=False),
        sa.Column("system", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False, server_default="mirror"),
        _jsonb("meta", "'{}'::jsonb"),
        _olusturma(),
        _in("tur", ("guard_event", "interaction", "silme"), "guard_outbox_tur_ck"),
        _in(
            "kaynak_tablo",
            ("ai_call", "asistan_mesaj", "guard_karar", "tool_call"),
            "guard_outbox_kaynak_ck",
        ),
    )
    op.create_index("guard_outbox_proje_ix", "guard_outbox", ["project_id", "olusturma"])

    op.create_table(
        "guard_gonderildi",
        _id(),
        _pid(),
        sa.Column("outbox_id", _UUID, nullable=False),
        sa.Column("sonuc", sa.Text(), nullable=False),
        sa.Column("hata", sa.Text(), nullable=True),
        _olusturma(),
        _in(
            "sonuc",
            ("accepted", "duplicate", "expired", "rejected", "skipped"),
            "guard_gonderildi_sonuc_ck",
        ),
        sa.UniqueConstraint("outbox_id", name="guard_gonderildi_outbox_uq"),
    )

    op.create_table(
        "guard_feed_imlec",
        _id(),
        _pid(),
        sa.Column("imlec", sa.Text(), nullable=False),
        _olusturma(),
    )
    op.create_index("guard_feed_imlec_proje_ix", "guard_feed_imlec", ["project_id", "olusturma"])

    for tablo in TABLOLAR:
        op.execute(f"REVOKE ALL ON {tablo} FROM tp_app")
        op.execute(f"GRANT SELECT, INSERT ON {tablo} TO tp_app")


def downgrade() -> None:
    yikici_downgrade_izni(revision, "append-only Guard denetim tabloları")
    denetim_bos_olmali(revision, TABLOLAR)
    for tablo in reversed(TABLOLAR):
        op.drop_table(tablo)
