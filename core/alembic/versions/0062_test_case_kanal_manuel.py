"""Elle test case ekleme (specs/015-manuel-case §4.1): `test_case.kanal` kümesine `manuel` eklenir.

- `test_case_kanal_ck` → `kanal IN ('ide', 'manuel', 'portal')`. Test Uzmanının portalda boş
  formdan yazdığı case `kanal='manuel'` ile `draft` olarak düşer (`POST /requirements/{id}/cases`).
- `case_uretim_kanal_ck` değişmez: elle case üretim satırı yazmaz (güncel üretimin numarasına
  eklenir, metamorfik türetmeyle aynı kural).

Downgrade yalnız `manuel` satırı yokken çalışır; aksi hâlde `RuntimeError` (satır silinmez,
ileri düzeltme gerekir).

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0062"
down_revision: str | None = "0061"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KISIT = "test_case_kanal_ck"
ESKI = ("ide", "portal")
YENI = ("ide", "manuel", "portal")


def _in(degerler: Sequence[str]) -> str:
    return "kanal IN (" + ", ".join(f"'{d}'" for d in sorted(degerler)) + ")"


def upgrade() -> None:
    op.drop_constraint(KISIT, "test_case", type_="check")
    op.create_check_constraint(KISIT, "test_case", _in(YENI))


def downgrade() -> None:
    sayi = (
        op.get_bind()
        .execute(sa.text("SELECT count(*) FROM test_case WHERE kanal = 'manuel'"))
        .scalar_one()
    )
    if sayi:
        raise RuntimeError(f"0062 geri alınamaz: test_case içinde {sayi} 'manuel' satırı var")
    op.drop_constraint(KISIT, "test_case", type_="check")
    op.create_check_constraint(KISIT, "test_case", _in(ESKI))
