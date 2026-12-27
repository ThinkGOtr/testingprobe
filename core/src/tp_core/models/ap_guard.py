"""Agent Probe Guard ve AP entegrasyonu tabloları (AP-URUNLESTIRME-ANALIZI v4.1 §5.4, §5.4a, §5.4d).

Migrasyon 0053 (`0053_ap_guard`) — altısı da **append-only** (`tp_app`: yalnız SELECT/INSERT) ve
proje kapsamlıdır. Gereksinime yabancı anahtar yoktur: demo sıfırlaması gereksinimi silerken
append-only kayda dokunmaz (CASCADE silme append-only'yi bozardı); bağ `requirement_id` değeridir.

- `guard_karar`: gereksinim girdisi kararı. Arama `(project_id, requirement_id, kaynak_hash)` son
  satırı; `mode` ve `policy_version` satırın öznitelikleridir. `decision='denetlenmedi'` AP'ye
  ulaşılamadığını, `kaynak` kararın nereden geldiğini (`ap` | `tp-t0` | `sim`) söyler.
- `guard_istisna`: feed'den gelen `exception.granted` / `exception.revoked` olayları.
- `guard_bulgu`: asenkron bulgular (feed `finding.created`) ve Temel güvenlik paketinin yerel T0a
  bulguları (`kaynak='tp-t0'`).
- `guard_outbox`: AP'ye gidecek kayıtların **referansı** (içerik değil): `kaynak_tablo` +
  `kaynak_id`. Gönderim anında içerik okunur ve maskelenir; kayıt silinmişse gönderilmez.
- `guard_gonderildi`: outbox satırının sonucu (UPDATE yerine yeni satır).
- `guard_feed_imlec`: AP feed imleci (son satır geçerli).

Migrasyon 0058 (`0058_guard_icerik`): `guard_icerik` — asenkron aynanın maskeli GEÇİCİ içeriği
(gözlemde araç sonucunun tam gövdesi, codegen çıktısı, gereksinim girdisi). Append-only DEĞİL:
`tp_app` SELECT/INSERT/DELETE; satır gönderim sonucu yazılınca ya da 8 gün sonra silinir.

Migrasyon 0060 (`0060_guard_pii_desen`): `guard_pii_desen` — AP'nin proje için onayladığı ek PII
desenleri (feed `policy.published`; yalnız doğrulamayı geçen `{kind, pattern}` listesi). Append-only
(`tp_app` SELECT/INSERT); geçerli küme projenin en son satırıdır.

Migrasyon 0054 (`0054_ap_entegrasyon`):

- `ai_sistemi_eslemesi`: `urun_kodu → ai_system_id` geri alınabilir eşleme (§5.4d veri göçü).
- `ap_asistan_isi`: AP'nin TP asistanını çağırma işi (§5.4a); `(project_id, run_id, case_id)`
  tekil (idempotensi anahtarı). Durum burada tutulur; asistan mesajı `mesaj_id`'dedir.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from tp_core.models.base import (
    Base,
    ProjeKapsamli,
    guncelleme_col,
    in_check,
    olusturma_col,
    uuid_pk,
)

GUARD_KARAR_DECISION = frozenset(
    {"allow", "allow_quoted", "warn", "redact", "block", "denetlenmedi"}
)
GUARD_KARAR_MODE = frozenset({"shadow", "enforce", "tp", "sim"})
GUARD_KAYNAK = frozenset({"ap", "tp-t0", "sim"})
GUARD_ISTISNA_OLAY = frozenset({"granted", "revoked"})
GUARD_OUTBOX_TUR = frozenset({"guard_event", "interaction", "silme"})
GUARD_OUTBOX_KAYNAK = frozenset(
    {"ai_call", "asistan_mesaj", "tool_call", "guard_karar", "guard_icerik"}  # guard_icerik: 0058
)
GUARD_GONDERIM_SONUC = frozenset({"accepted", "duplicate", "rejected", "skipped", "expired"})
AP_ASISTAN_ISI_DURUM = frozenset({"queued", "running", "done", "error"})
AP_ASISTAN_PURPOSE = frozenset({"replay", "try", "run"})


class GuardKarar(ProjeKapsamli, Base):
    __tablename__ = "guard_karar"
    __table_args__ = (
        in_check("decision", GUARD_KARAR_DECISION, "guard_karar_decision_ck"),
        in_check("mode", GUARD_KARAR_MODE, "guard_karar_mode_ck"),
        in_check("kaynak", GUARD_KAYNAK, "guard_karar_kaynak_ck"),
        Index("guard_karar_arama_ix", "project_id", "requirement_id", "kaynak_hash", "olusturma"),
        Index("guard_karar_check_ix", "check_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    requirement_id: Mapped[uuid.UUID | None]
    kaynak_hash: Mapped[str]
    system: Mapped[str]
    check_id: Mapped[str | None]
    decision: Mapped[str]
    mode: Mapped[str]
    policy_version: Mapped[str | None]
    kaynak: Mapped[str]
    # Bulgular yalnız kod/konum/ciddiyet taşır (metin yok; span maskeli segment koordinatı).
    bulgular: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    degraded: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    olusturma: Mapped[datetime] = olusturma_col()


class GuardIstisna(ProjeKapsamli, Base):
    __tablename__ = "guard_istisna"
    __table_args__ = (
        in_check("olay", GUARD_ISTISNA_OLAY, "guard_istisna_olay_ck"),
        UniqueConstraint("project_id", "exception_id", "olay", name="guard_istisna_olay_uq"),
        Index("guard_istisna_hash_ix", "project_id", "kaynak_hash", "olusturma"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    exception_id: Mapped[str]
    check_id: Mapped[str]
    kaynak_hash: Mapped[str]
    olay: Mapped[str]
    veren: Mapped[str | None]
    gerekce: Mapped[str | None]
    son_gecerlilik: Mapped[datetime | None]
    feed_seq: Mapped[str | None]
    olusturma: Mapped[datetime] = olusturma_col()


class GuardBulgu(ProjeKapsamli, Base):
    __tablename__ = "guard_bulgu"
    __table_args__ = (
        in_check("kaynak", GUARD_KAYNAK, "guard_bulgu_kaynak_ck"),
        Index("guard_bulgu_is_ix", "project_id", "workflow_id", "olusturma"),
        Index("guard_bulgu_check_ix", "check_id"),
        Index(
            "guard_bulgu_feed_uq",
            "project_id",
            "feed_seq",
            unique=True,
            postgresql_where=text("feed_seq IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    check_id: Mapped[str | None]
    system: Mapped[str]
    channel: Mapped[str]
    decision: Mapped[str]
    mode: Mapped[str]
    severity: Mapped[str]
    bulgu: Mapped[str]
    kaynak: Mapped[str]
    kaynak_hash: Mapped[str | None]
    workflow_id: Mapped[uuid.UUID | None]
    requirement_id: Mapped[uuid.UUID | None]
    korelasyon: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    feed_seq: Mapped[str | None]
    olusturma: Mapped[datetime] = olusturma_col()


class GuardOutbox(ProjeKapsamli, Base):
    __tablename__ = "guard_outbox"
    __table_args__ = (
        in_check("tur", GUARD_OUTBOX_TUR, "guard_outbox_tur_ck"),
        in_check("kaynak_tablo", GUARD_OUTBOX_KAYNAK, "guard_outbox_kaynak_ck"),
        Index("guard_outbox_proje_ix", "project_id", "olusturma"),
        Index("guard_outbox_tur_ix", "project_id", "tur", "olusturma"),  # 0057
        # 0063 (e2e tur 1, VS-15): teslim durumu / silme aramaları (kaynak ve etkileşim kimliği).
        Index("guard_outbox_kaynak_ix", "project_id", "tur", "kaynak_id"),
        Index(
            "guard_outbox_etkilesim_ix",
            "project_id",
            "tur",
            text("(meta ->> 'etkilesim_id')"),
            postgresql_where=text("(meta ->> 'etkilesim_id') IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tur: Mapped[str]
    kaynak_tablo: Mapped[str]
    kaynak_id: Mapped[uuid.UUID]
    system: Mapped[str]
    channel: Mapped[str | None]
    reason: Mapped[str] = mapped_column(server_default="mirror", default="mirror")
    # İçerik YOK: yalnız küçük meta (yon, karar, check_id, iş kimliği ...).
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    olusturma: Mapped[datetime] = olusturma_col()


class GuardIcerik(ProjeKapsamli, Base):
    __tablename__ = "guard_icerik"
    __table_args__ = (Index("guard_icerik_proje_ix", "project_id", "olusturma"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    # [{id, text, source}] — maskeli, ≤32 KB segmentler, toplam ≤224 KB.
    segmentler: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    korelasyon: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    olusturma: Mapped[datetime] = olusturma_col()


class GuardGonderildi(ProjeKapsamli, Base):
    __tablename__ = "guard_gonderildi"
    __table_args__ = (
        in_check("sonuc", GUARD_GONDERIM_SONUC, "guard_gonderildi_sonuc_ck"),
        UniqueConstraint("outbox_id", name="guard_gonderildi_outbox_uq"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    outbox_id: Mapped[uuid.UUID]
    sonuc: Mapped[str]
    hata: Mapped[str | None]
    olusturma: Mapped[datetime] = olusturma_col()


class GuardFeedImlec(ProjeKapsamli, Base):
    __tablename__ = "guard_feed_imlec"
    __table_args__ = (Index("guard_feed_imlec_proje_ix", "project_id", "olusturma"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    imlec: Mapped[str]
    olusturma: Mapped[datetime] = olusturma_col()


class GuardPiiDesen(ProjeKapsamli, Base):
    __tablename__ = "guard_pii_desen"
    __table_args__ = (
        UniqueConstraint("project_id", "feed_seq", name="guard_pii_desen_feed_uq"),
        Index("guard_pii_desen_proje_ix", "project_id", "olusturma"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    policy_version: Mapped[str] = mapped_column(String(32))
    # [{kind, pattern}] — yalnız `pii_desen.desen_reddi`'ni geçenler.
    desenler: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    reddedilen: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    ozet: Mapped[str] = mapped_column(String(80))
    feed_seq: Mapped[str] = mapped_column(String(64))
    olusturma: Mapped[datetime] = olusturma_col()


class AiSistemiEslemesi(ProjeKapsamli, Base):
    __tablename__ = "ai_sistemi_eslemesi"
    __table_args__ = (UniqueConstraint("project_id", "urun_kodu", name="ai_sistemi_eslemesi_uq"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    urun_kodu: Mapped[str]
    ai_system_id: Mapped[str]
    olusturan: Mapped[str]
    olusturma: Mapped[datetime] = olusturma_col()


class ApAsistanIsi(ProjeKapsamli, Base):
    __tablename__ = "ap_asistan_isi"
    __table_args__ = (
        in_check("durum", AP_ASISTAN_ISI_DURUM, "ap_asistan_isi_durum_ck"),
        in_check("purpose", AP_ASISTAN_PURPOSE, "ap_asistan_isi_purpose_ck"),
        UniqueConstraint("project_id", "run_id", "case_id", name="ap_asistan_isi_idem_uq"),
        Index("ap_asistan_isi_proje_ix", "project_id", "olusturma"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[str]
    case_id: Mapped[str] = mapped_column(server_default="", default="")
    purpose: Mapped[str]
    initiated_by: Mapped[str]
    durum: Mapped[str] = mapped_column(server_default="queued", default="queued")
    hata: Mapped[str | None]
    mesaj_id: Mapped[uuid.UUID | None]
    job_id: Mapped[uuid.UUID | None]
    # İstek (mesajlar dahil) ve tamamlanınca maskeli sonuç (AssistantJobStatus alanları).
    istek: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
    sonuc: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    olusturma: Mapped[datetime] = olusturma_col()
    guncelleme: Mapped[datetime] = guncelleme_col()
