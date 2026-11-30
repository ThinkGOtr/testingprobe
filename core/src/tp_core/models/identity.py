"""Kimlik: portal kullanıcıları ve MCP (IDE) kanalı token'ları."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, false, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from tp_core.models import enums
from tp_core.models.base import Base, ProjeKapsamli, in_check, olusturma_col, uuid_pk


class AppUser(Base):
    __tablename__ = "app_user"
    __table_args__ = (in_check("rol", enums.ROLLER, "app_user_rol_ck"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    kullanici_adi: Mapped[str] = mapped_column(unique=True)
    rol: Mapped[str]
    parola_hash: Mapped[str]
    olusturma: Mapped[datetime] = olusturma_col()  # 0002: NOT NULL
    # 0019: dış iptal sayacı (AI Probe oturum kontrolü `valid=false` → artar); çerezin `ae` alanı
    # ve `api_token.auth_epoch` bununla eşleşmezse reddedilir.
    auth_epoch: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    # 0019: kişi adı (JIT hesabında devir yanıtındaki `name`); yalnızca gösterim.
    ad_soyad: Mapped[str | None]
    # 0020: adın kaynağı; "aiprobe" = JIT'te AI Probe devrindeki `name` (TP doğrulamaz, portal
    # "AI Probe" diye belirtir). Boş = yerel/yapılandırılmış.
    ad_kaynak: Mapped[str | None]
    # 0044: son seçili proje (Home pid); giriş bunu tercih eder (TP-COK-PROJE-PLANI §6.1).
    secili_proje: Mapped[str | None] = mapped_column(String(64))


class ApiToken(ProjeKapsamli, Base):
    """8 saatlik kapsamlı bearer token; yalnızca sha256 özeti saklanır (§8.3)."""

    __tablename__ = "api_token"
    __table_args__ = (
        in_check("kapsam", enums.TOKEN_KAPSAM, "api_token_kapsam_ck"),
        Index("api_token_user_ix", "user_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    kapsam: Mapped[str]
    token_hash: Mapped[str] = mapped_column(unique=True)
    son_kullanma: Mapped[datetime]
    iptal: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)
    son_kullanim: Mapped[datetime | None]
    # Üretim anındaki parola hash'inin parmak izi (0003); parola değişince token geçersizdir.
    parola_izi: Mapped[str | None]
    # 0019: üretim anındaki sahibin `app_user.auth_epoch`'u; dış iptalde token düşer.
    auth_epoch: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    # 0019: token'ı üreten AI Probe oturumunun `auth_time`'ı (epoch sn). Oturum kontrolü bu
    # değerle yapılır: üretimden önceki iptal (`tokens_valid_after_time > auth_time`) de düşürür.
    # Yerel oturumdan üretilmiş token'da boş (kontrol, sahip bağlıysa üretim anıyla yapılır).
    # `acr` ve `session_epoch_ms` de üreten oturumdan kopyalanır (CONTRACT v1.2 session/check).
    auth_time: Mapped[int | None] = mapped_column(BigInteger)
    acr: Mapped[str | None]
    session_epoch_ms: Mapped[int | None] = mapped_column(BigInteger)
    olusturma: Mapped[datetime] = olusturma_col()
    # 0020: home'a ulaşılamayan ilk kontrol anı (kesintisiz degraded penceresi; başarılı kontrolde
    # boşalır). `aiprobe.DEGRADED_MAX_S` aşılınca token home yeniden doğrulayana dek reddedilir.
    degraded_baslangic: Mapped[datetime | None]


class Oturum(Base):
    """Portal oturumu (0003): çerez `sid` taşır; çıkışta `iptal_zamani` dolar ve çerez ölür."""

    __tablename__ = "oturum"
    __table_args__ = (Index("oturum_user_ix", "user_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    son_kullanma: Mapped[datetime]
    iptal_zamani: Mapped[datetime | None]
    olusturma: Mapped[datetime] = olusturma_col()
    # 0019 (AI Probe oturumu; yerel oturumda boş): kişi uid'si, devirdeki `auth_time` (epoch sn),
    # `acr` ("1"|"2"; MFA), `session_epoch_ms` (devir kodunun üretildiği an, ms; CONTRACT v1.2
    # iptal kuralı), son başarılı `/v1/session/check` zamanı ve kişinin ürün→rol haritası
    # (`products`, değiştirici için; devir/kontrol yanıtından).
    external_uid: Mapped[str | None]
    auth_time: Mapped[int | None] = mapped_column(BigInteger)
    acr: Mapped[str | None]
    session_epoch_ms: Mapped[int | None] = mapped_column(BigInteger)
    son_kontrol: Mapped[datetime | None]
    urunler: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # 0043 (Config R1): devirdeki AI Probe organizasyon / proje kimliği (`redeem` `org_id`,
    # `project_id`; isteğe bağlı). Yalnız bağlam: yetki yine `app_user.rol` ile.
    org_id: Mapped[str | None] = mapped_column(String(64))
    project_id: Mapped[str | None] = mapped_column(String(64))
    # 0020: home'a ulaşılamayan ilk kontrol anı; `aiprobe.DEGRADED_MAX_S` aşılınca oturum düşer.
    degraded_baslangic: Mapped[datetime | None]
    # 0056 (AP-ÜRÜNLEŞTİRME G7, CONTRACT v1.8): redeem `ctx_seed`. Kullanıcı adına Home ayar yazımı
    # (`POST /v1/ctx-token` → `PATCH /v1/config`) için; hiçbir yanıtta/logda görünmez.
    ctx_seed: Mapped[str | None] = mapped_column(String(128))


class KimlikBagi(Base):
    """AI Probe kişisi (`external_uid`) ↔ TP rol hesabı (0019). Bir hesap tek kişiye bağlıdır;
    bir kişi birden çok rol hesabına bağlanabilir. Yetki yine `app_user.rol` ile verilir."""

    __tablename__ = "kimlik_bagi"
    __table_args__ = (Index("kimlik_bagi_external_ix", "external_uid"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    external_uid: Mapped[str]
    app_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), unique=True
    )
    olusturma: Mapped[datetime] = olusturma_col()


class KisiSilmeMezar(Base):
    """Kişi başvurusu mezar taşı (0059, kod-tur3 Y3-Ö1/T3-Ö2): başvuru kimliği ↔ silinen kişinin
    TP rol hesabı. Kimlik bağı silindikten sonra da aynı başvurunun yeniden yürütmesi kişiyi
    bulur (açık sohbet `partial` kalır; AP'ye aynı takma adlar gider). Kişisel veri içermez
    (başvuru kimliği + takma kimlik olan hesap UUID'si); `tp_app` UPDATE/DELETE yapamaz."""

    __tablename__ = "kisi_silme_mezar"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    app_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True
    )
    olusturma: Mapped[datetime] = olusturma_col()
