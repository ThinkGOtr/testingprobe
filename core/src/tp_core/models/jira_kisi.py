"""Jira kişi görünen adı önbelleği (canlı duman 4 T-2/T-3; migrasyon 0061).

`jira_kisi_adi(project_id, account_id)` → Jira `displayName`. Yalnız gösterim içindir
(Ayarlar'daki PO onaycıları, gereksinim ayrıntısındaki PO onaylayanı); yetki kararında ASLA
kullanılmaz.

Neden tablo: Jira OAuth (3LO) kipinde bağlantı token'ı yalnız core-worker'da alınabilir
(`TP_BAGLANTI_TOKENI=1`); core-api Jira'ya çıkamaz. Adları worker PO turunda Jira'dan (`GET /user`)
çözüp buraya yazar, API buradan okur. Satır yeniden üretilebilir bir önbellektir (kaynak Jira).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from tp_core.models.base import Base, ProjeKapsamli, guncelleme_col, uuid_pk


class JiraKisiAdi(ProjeKapsamli, Base):
    __tablename__ = "jira_kisi_adi"
    __table_args__ = (UniqueConstraint("project_id", "account_id", name="jira_kisi_adi_uq"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[str] = mapped_column(String(128))
    gorunen_ad: Mapped[str] = mapped_column(String(255))
    guncelleme: Mapped[datetime] = guncelleme_col()
