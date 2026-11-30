"""Bakım kipi ara katmanı: "AI Probe bekleniyor" (AP-ÜRÜNLEŞTİRME L1, §8.0.4 G10, §8.3a).

Home'a ulaşılamıyor ve son bilinen config (LKG) 24 saatten eskiyse
(`home_config.durum.bakim_nedeni`) TP bağımsız çalışma kipine GEÇMEZ: giriş ve yazma kapanır,
okuma ve sağlık açık kalır.

- Güvensiz yöntemler (POST/PUT/PATCH/DELETE) → 503 `home_unavailable_maintenance`. Tek istisna
  çıkış (`POST /auth/logout`): oturum kapatmak hiçbir şeyi değiştirmez ve güvenli yöndür.
- Giriş uçları (`/auth/login`, `/auth/aiprobe/login`, `/auth/aiprobe/callback`, rol seçimi) GET
  dahil kapalı.
- Diğer GET/HEAD/OPTIONS istekleri (okuma, `/health`, SSE) geçer.

Saf ASGI (BaseHTTPMiddleware değil): SSE akışını tamponlamaz. `CONFIG_SOURCE=env` iken hiçbir şey
yapmaz (bugünkü davranış).
"""

from __future__ import annotations

import json

from starlette.types import ASGIApp, Receive, Scope, Send

from tp_core.home_config import durum

KOD = "home_unavailable_maintenance"
METIN = (
    "AI Probe bekleniyor: Testing Probe şu an AI Probe'a ulaşamıyor ve son bilinen ayarların "
    "süresi "
    "doldu. Okuma açık; giriş ve değişiklikler AI Probe yeniden erişilebilir olunca açılır."
)
GUVENLI = frozenset({"GET", "HEAD", "OPTIONS"})
SERBEST_YAZMA = ("/auth/logout",)
GIRIS_YOLLARI = (
    "/auth/login",
    "/auth/aiprobe/login",
    "/auth/aiprobe/callback",
    "/auth/aiprobe/rol-sec",
    "/auth/aiprobe/rol-degistir",
)


def engellenir_mi(yontem: str, yol: str) -> bool:
    """Bakım kipinde bu istek reddedilir mi? (Kipin açık olduğu varsayılır.)"""
    yol = yol.rstrip("/") or "/"
    if any(yol.endswith(g) for g in GIRIS_YOLLARI):
        return True
    if yontem.upper() in GUVENLI:
        return False
    return not any(yol.endswith(s) for s in SERBEST_YAZMA)


class BakimKipi:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            neden = durum.bakim_nedeni()
        except Exception:  # durum okunamazsa istek kendi yolunu izler
            neden = None
        if neden is None or not engellenir_mi(scope.get("method", "GET"), scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        govde = json.dumps(
            {"detail": METIN, "kod": KOD, "neden": neden}, ensure_ascii=False
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 503,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(govde)).encode()),
                    (b"cache-control", b"no-store"),
                    (b"retry-after", b"60"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": govde})
