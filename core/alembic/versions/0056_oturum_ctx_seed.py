"""AI Probe oturumuna Home kullanıcı bağlam tohumu `oturum.ctx_seed` (AP-ÜRÜNLEŞTİRME G7).

Home redeem yanıtına `ctx_seed` ekledi ((ürün, uid, oturum) bağlı, Home anahtarıyla türetilmiş). TP
bunu oturumda saklar ve kullanıcı adına ürün ayarı yazmadan önce `POST /v1/ctx-token` ile kısa
ömürlü (5 dk) kullanıcı token'ına çevirir (`PATCH /v1/config` + `X-Aiprobe-User-Token`). Yalnız boş
olabilen sütun ekler; mevcut oturumlar NULL kalır (ayar yazımı için yeniden giriş istenir).
Downgrade sütunu siler (yalnız `TP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` ile, SRE-Ö12).

Numara: 0053–0055 AP entegrasyonu şeridine (T) ayrıldı; bu göç onlardan bağımsızdır (yalnız
`oturum`'a sütun). Şeritler birleşirken `down_revision` zincirin son başına (0055) taşındı.

Revision ID: 0056
Revises: 0055
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from tp_core.db.migrasyon_koruma import yikici_downgrade_izni

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("oturum", sa.Column("ctx_seed", sa.String(128), nullable=True))


def downgrade() -> None:
    yikici_downgrade_izni(revision, "oturum.ctx_seed")
    op.drop_column("oturum", "ctx_seed")
