"""AP entegrasyonu: ajan testi sözleşmesi göçü ve AP'nin asistan çağrısı (v4.1 §5.4a, §5.4d).

- `ajan_urunu_baglantisi.ai_system_id`, `ajan_testi_talebi.ai_system_id` (NULL olabilir): Home
  `project.ai_systems[].id`. `urun_kodu` korunur (geri alınabilir göç); doldurma uygulamada
  `ai_sistemi_eslemesi` tablosundan yapılır (`features.agent_probe.goc`).
- `ai_sistemi_eslemesi`: `urun_kodu → ai_system_id` eşlemesi (tam DML; eşleme düzeltilebilir).
- `ap_asistan_isi`: AP → TP asistan çağırma işi; `(project_id, run_id, case_id)` tekil.
- `asistan_mesaj.tetik` kümesine `ap` eklenir (AP çağrısı; kullanıcı haklarından düşmez, bekleyen
  soru tekilliğine girmez). `asistan_sohbet.gizli`: AP sohbeti kullanıcı listesinde görünmez.

Downgrade yalnız `tetik='ap'` mesajı yokken çalışır (aksi halde `RuntimeError`).

Revision ID: 0054
Revises: 0053
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from tp_core.db.migrasyon_koruma import yikici_downgrade_izni

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def _zaman(ad: str) -> sa.Column:
    return sa.Column(
        ad, sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )


def upgrade() -> None:
    op.add_column("ajan_urunu_baglantisi", sa.Column("ai_system_id", sa.Text(), nullable=True))
    op.add_column("ajan_testi_talebi", sa.Column("ai_system_id", sa.Text(), nullable=True))

    op.create_table(
        "ai_sistemi_eslemesi",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("urun_kodu", sa.Text(), nullable=False),
        sa.Column("ai_system_id", sa.Text(), nullable=False),
        sa.Column("olusturan", sa.Text(), nullable=False),
        _zaman("olusturma"),
        sa.UniqueConstraint("project_id", "urun_kodu", name="ai_sistemi_eslemesi_uq"),
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ai_sistemi_eslemesi TO tp_app")

    op.create_table(
        "ap_asistan_isi",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("case_id", sa.Text(), nullable=False, server_default=""),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("initiated_by", sa.Text(), nullable=False),
        sa.Column("durum", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("hata", sa.Text(), nullable=True),
        sa.Column("mesaj_id", _UUID, nullable=True),
        sa.Column("job_id", _UUID, nullable=True),
        sa.Column(
            "istek", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("sonuc", postgresql.JSONB(), nullable=True),
        _zaman("olusturma"),
        _zaman("guncelleme"),
        sa.CheckConstraint(
            "durum IN ('done', 'error', 'queued', 'running')", name="ap_asistan_isi_durum_ck"
        ),
        sa.CheckConstraint("purpose IN ('replay', 'run', 'try')", name="ap_asistan_isi_purpose_ck"),
        sa.UniqueConstraint("project_id", "run_id", "case_id", name="ap_asistan_isi_idem_uq"),
    )
    op.create_index("ap_asistan_isi_proje_ix", "ap_asistan_isi", ["project_id", "olusturma"])
    op.execute("GRANT SELECT, INSERT, UPDATE ON ap_asistan_isi TO tp_app")

    op.add_column(
        "asistan_sohbet",
        sa.Column("gizli", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.drop_constraint("asistan_mesaj_tetik_deger_ck", "asistan_mesaj", type_="check")
    op.create_check_constraint(
        "asistan_mesaj_tetik_deger_ck", "asistan_mesaj", "tetik IN ('ap', 'kullanici', 'otomatik')"
    )
    op.drop_constraint("asistan_mesaj_tetik_ck", "asistan_mesaj", type_="check")
    op.create_check_constraint(
        "asistan_mesaj_tetik_ck",
        "asistan_mesaj",
        "tetik IN ('ap', 'kullanici') OR (ust_mesaj_id IS NOT NULL AND amac = 'assistant_deep')",
    )


def downgrade() -> None:
    yikici_downgrade_izni(
        revision, "ap_asistan_isi, ai_sistemi_eslemesi, ai_system_id ve asistan_sohbet.gizli"
    )
    baglanti = op.get_bind()
    sayi = baglanti.execute(sa.text("SELECT count(*) FROM asistan_mesaj WHERE tetik = 'ap'"))
    if sayi.scalar_one():
        raise RuntimeError("tetik='ap' mesajları var; downgrade yerine ileri düzeltme gerekir")
    op.drop_constraint("asistan_mesaj_tetik_ck", "asistan_mesaj", type_="check")
    op.create_check_constraint(
        "asistan_mesaj_tetik_ck",
        "asistan_mesaj",
        "tetik = 'kullanici' OR (ust_mesaj_id IS NOT NULL AND amac = 'assistant_deep')",
    )
    op.drop_constraint("asistan_mesaj_tetik_deger_ck", "asistan_mesaj", type_="check")
    op.create_check_constraint(
        "asistan_mesaj_tetik_deger_ck", "asistan_mesaj", "tetik IN ('kullanici', 'otomatik')"
    )
    op.drop_column("asistan_sohbet", "gizli")
    op.drop_table("ap_asistan_isi")
    op.drop_table("ai_sistemi_eslemesi")
    op.drop_column("ajan_testi_talebi", "ai_system_id")
    op.drop_column("ajan_urunu_baglantisi", "ai_system_id")
