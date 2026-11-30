"""Ürünler arası çağrı kimliği — TP'ye gelen servis çağrılarının SA listesi doğrulayıcısı.

CONTRACT v1.7 "Ürünler arası çağrı kimliği": `Authorization: Bearer <Google OIDC ID token>`,
imza Google JWKS (`aiprobe.dogrulayici()`), `aud = AIPROBE_TP_AUDIENCE` (tanımsızsa TP `app_url`'i
`https://testing.aiprobe.antreklabs.com`), `email_verified` ve `email` ∈ uca özgü SA listesi.

- Home SA (`AIPROBE_HOME_SA`): Home'un TP'ye açılan uçları (bağlama vekili, kurulum olayı …).
- AP SA (`AIPROBE_AP_SA`, vars. `ap-run@aiprobe-platform.iam.gserviceaccount.com`): YALNIZ
  `/api/ap/v1/agents/assistant/jobs` uçları. Başka uçlar bu yardımcıyı AP SA'sıyla çağırmaz.

Ayrıntı (hangi kontrolün düştüğü) yalnız loga yazılır; yanıt 401/403 genel metindir.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Iterable
from typing import Final

from fastapi import Request

from tp_core.api.errors import KodluHata
from tp_core.auth import aiprobe
from tp_core.config import get_settings

log = logging.getLogger(__name__)

VARSAYILAN_TP_AUDIENCE: Final = "https://testing.aiprobe.antreklabs.com"
VARSAYILAN_AP_SA: Final = "ap-run@aiprobe-platform.iam.gserviceaccount.com"


def tp_audience() -> str:
    return (get_settings().aiprobe_tp_audience or "").strip() or VARSAYILAN_TP_AUDIENCE


def home_sa() -> str:
    return (get_settings().aiprobe_home_sa or "").strip().lower()


def ap_sa() -> str:
    return ((get_settings().aiprobe_ap_sa or "").strip() or VARSAYILAN_AP_SA).lower()


def dogrula(request: Request, izinli: Iterable[str], *, uc: str) -> str:
    """Çağıranın SA e-postası (küçük harf). Liste boşsa 503; token yok/geçersiz 401; listede
    değil 403."""
    liste = [e.strip().lower() for e in izinli if e and e.strip()]
    if not liste:
        raise KodluHata(503, "kimlik_servisi_yok", "Servis kimliği yapılandırılmamış")
    tur, _, token = request.headers.get("authorization", "").partition(" ")
    if tur.lower() != "bearer" or not token.strip():
        raise KodluHata(401, "yetkisiz", "Servis kimliği gerekli", {"WWW-Authenticate": "Bearer"})
    try:
        iddialar = aiprobe.dogrulayici()(token.strip(), tp_audience())
    except Exception as exc:  # imza/aud/iss/süre: ayrıntı yalnız logda
        log.warning("%s: servis kimliği doğrulanamadı (%s)", uc, type(exc).__name__)
        raise KodluHata(
            401, "yetkisiz", "Servis kimliği doğrulanamadı", {"WWW-Authenticate": "Bearer"}
        ) from exc
    email = str(iddialar.get("email") or "").strip().lower()
    eslesme = any(hmac.compare_digest(email.encode(), e.encode()) for e in liste)
    if iddialar.get("email_verified") is not True or not eslesme:
        log.warning("%s: yetkisiz servis hesabı reddedildi", uc)
        raise KodluHata(403, "yasak", "Bu uç bu servis kimliğine açık değildir")
    return email
