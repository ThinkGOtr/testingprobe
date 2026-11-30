"""Yıkıcı downgrade koruması (SRE-Ö12).

TP'de downgrade yasaktır; geri dönüş = eski paket + yeni şema (bayraklar kapalı). Veri kaybettiren
bir downgrade yalnız `TP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` ile çalışır (geliştirme / test). Salt
ekleme (append-only) denetim tablolarında satır varsa bayrak da yetmez; ayrıca
`TP_ALLOW_AUDIT_LOSS=1` gerekir (denetim kaydının silinmesi bilinçli ikinci onaydır).
"""

from __future__ import annotations

import os
from collections.abc import Iterable

import sqlalchemy as sa
from alembic import op

from tp_core.proje.orm import TUM_PROJELER

YIKICI_BAYRAK = "TP_ALLOW_DESTRUCTIVE_DOWNGRADE"
DENETIM_BAYRAK = "TP_ALLOW_AUDIT_LOSS"


def _acik(ad: str) -> bool:
    return (os.environ.get(ad) or "").strip() == "1"


def yikici_downgrade_izni(revizyon: str, kayip: str) -> None:
    """Bayrak yoksa downgrade'i reddeder; `kayip` neyin silineceğini söyler."""
    if not _acik(YIKICI_BAYRAK):
        raise RuntimeError(
            f"{revizyon} downgrade'i veri siler ({kayip}); TP'de downgrade yerine ileri düzeltme "
            f"yapılır. Yalnız geliştirmede: {YIKICI_BAYRAK}=1"
        )


def denetim_bos_olmali(revizyon: str, tablolar: Iterable[str]) -> None:
    """Append-only denetim tablolarından biri doluysa ikinci onay olmadan reddeder."""
    if _acik(DENETIM_BAYRAK):
        return
    baglanti = op.get_bind()
    dolu = [
        t
        for t in tablolar
        # Kurulum geneli varlık sorgusu (tüm projeler): proje süzgecinden bilerek muaf.
        if baglanti.execute(
            sa.text(f"SELECT EXISTS (SELECT 1 FROM {t})").execution_options(**{TUM_PROJELER: True})
        ).scalar()
    ]
    if dolu:
        raise RuntimeError(
            f"{revizyon} downgrade'i dolu denetim tablolarını düşürür ({', '.join(dolu)}); "
            f"reddedildi. Denetim kaydını bilerek silmek için ayrıca {DENETIM_BAYRAK}=1"
        )
