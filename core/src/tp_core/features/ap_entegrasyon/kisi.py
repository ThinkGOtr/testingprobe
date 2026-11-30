"""Kişi başvurusu (KVKK md. 11) — TP ayağı (CONTRACT v1.10 (7); veri-KVKK Y-Ö5).

Home sırayla çağırır (yalnız Home SA'sı, TP örneğinin kendi audience'ıyla):

1. `POST /api/internal/privacy/person-actors {uid, request_id}` → `{actors: [str]}`: kişinin
   AP'deki etkileşim aktörü takma adları (`anon:<HMAC>`). Anahtar yalnız TP'dedir; kişinin
   bağlı her TP rol hesabı (`kimlik_bagi`) ve anahtar geçişinde eski anahtarlı takma ad döner.
2. (AP `person-delete` bu takma adlarla)
3. `POST /api/internal/privacy/person-delete {uid, request_id}` → `{status, deleted, kept}`:
   - Her projede kişinin asistan sohbetleri (mesajlar CASCADE), öneri geri bildirimleri ve
     güvenlik olayları fiziksel silinir; AP'ye gitmiş etkileşimler için önce silme olayı outbox'a
     yazılır (§11.2-12). Açık (`pending`/`running`) cevabı olan sohbet silinmez → `partial`.
   - Oturumlar ve API token'ları silinir; kimlik bağı kaldırılır; rol hesabı anonimleştirilir
     (ad, kullanıcı adı, parola) ve `auth_epoch` artırılır. Hesap satırı iş kayıtlarının
     (gereksinim, karar …) yabancı anahtarı olduğu için silinmez; artık kişiyi tanımlamaz.
   - `kept`: append-only denetim kayıtları (`audit_event`, `ai_call`, `tool_call`) — kişiyi yalnız
     takma kimlikle (hesap UUID'si) taşır; yasal saklama gereği silinmez.
   İdempotent: ikinci çağrı `done` ve sıfır sayılar döner.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from typing import Any, Final

from sqlalchemy import text

KEPT: Final = ("audit_event", "ai_call", "tool_call")


def hesaplar(conn: Any, uid: str) -> list[uuid.UUID]:
    return [
        r[0]
        for r in conn.execute(
            text("SELECT app_user_id FROM kimlik_bagi WHERE external_uid = :u ORDER BY olusturma"),
            {"u": uid},
        )
    ]


def aktorler(uid: str) -> list[str]:
    from tp_core.db import get_engine
    from tp_core.features.assistant.etkilesim import aktor_takma_adlari

    with get_engine().connect() as c:
        hs = hesaplar(c, uid)
    out: list[str] = []
    for h in hs:
        out += [a for a in aktor_takma_adlari(h) if a not in out]
    return out


def _proje_sil(pid: str, ids: list[uuid.UUID]) -> tuple[dict[str, int], int]:
    from tp_core.db import get_engine
    from tp_core.features.assistant import etkilesim
    from tp_core.proje.baglam import proje_icinde

    sayi = {"asistan_sohbet": 0, "asistan_oneri_geri_bildirim": 0, "asistan_guvenlik_olay": 0}
    with proje_icinde(pid, kaynak="sistem"), get_engine().begin() as c:
        sohbetler = [
            r[0]
            for r in c.execute(
                text(
                    "SELECT s.id FROM asistan_sohbet s WHERE s.project_id = :pid "
                    "AND s.kullanici_id = ANY(:ids) AND NOT EXISTS (SELECT 1 FROM asistan_mesaj m "
                    "WHERE m.project_id = :pid AND m.sohbet_id = s.id "
                    "AND m.durum IN ('pending', 'running'))"
                ),
                {"pid": pid, "ids": ids},
            )
        ]
        acik = int(
            c.execute(
                text(
                    "SELECT count(*) FROM asistan_sohbet WHERE project_id = :pid "
                    "AND kullanici_id = ANY(:ids)"
                ),
                {"pid": pid, "ids": ids},
            ).scalar_one()
        ) - len(sohbetler)
        for sid in sohbetler:
            etkilesim.silme_yaz(c, sohbet_id=sid)  # AP içerik silmesi (outbox; süresiz)
        if sohbetler:
            sayi["asistan_sohbet"] = c.execute(
                text("DELETE FROM asistan_sohbet WHERE project_id = :pid AND id = ANY(:s)"),
                {"pid": pid, "s": sohbetler},
            ).rowcount
        for tablo in ("asistan_oneri_geri_bildirim", "asistan_guvenlik_olay"):
            sayi[tablo] = c.execute(
                text(f"DELETE FROM {tablo} WHERE project_id = :pid AND kullanici_id = ANY(:ids)"),
                {"pid": pid, "ids": ids},
            ).rowcount
        c.execute(
            text("DELETE FROM api_token WHERE project_id = :pid AND user_id = ANY(:ids)"),
            {"pid": pid, "ids": ids},
        )
    return sayi, acik


def kisi_sil(uid: str, request_id: str) -> dict[str, Any]:
    from tp_core.audit.chain import append_audit
    from tp_core.db import get_engine
    from tp_core.proje import kurulu_projeler

    eng = get_engine()
    with eng.connect() as c:
        ids = hesaplar(c, uid)
        pidler = kurulu_projeler(c)
    toplam: dict[str, int] = {}
    acik = 0
    if ids:
        for pid in pidler:
            sayi, a = _proje_sil(pid, ids)
            acik += a
            for k, v in sayi.items():
                toplam[k] = toplam.get(k, 0) + int(v or 0)
        with eng.begin() as c:
            c.execute(text("DELETE FROM oturum WHERE user_id = ANY(:ids)"), {"ids": ids})
            for h in ids:
                ad = "silindi-" + hashlib.sha256(f"{h}".encode()).hexdigest()[:16]
                c.execute(
                    text(
                        "UPDATE app_user SET kullanici_adi = :k, ad_soyad = NULL, "
                        "ad_kaynak = NULL, parola_hash = :p, auth_epoch = auth_epoch + 1 "
                        "WHERE id = :i"
                    ),
                    {"k": ad, "p": "!silindi:" + secrets.token_hex(16), "i": h},
                )
            toplam["kimlik_bagi"] = c.execute(
                text("DELETE FROM kimlik_bagi WHERE external_uid = :u"), {"u": uid}
            ).rowcount
            toplam["app_user_anonim"] = len(ids)
    durum = "partial" if acik else "done"
    if pidler:
        from tp_core.proje.baglam import proje_icinde

        with proje_icinde(pidler[0], kaynak="sistem"), eng.begin() as c:
            # uid denetime yazılmaz (yalnız istek kimliği ve sayılar).
            append_audit(
                c,
                "svc:home",
                "privacy.person_deleted",
                None,
                {"request_id": request_id[:64], "status": durum, "hesap": len(ids), **toplam},
            )
    out: dict[str, Any] = {"status": durum, "deleted": toplam, "kept": list(KEPT)}
    if acik:
        out["kept"] = [*KEPT, "asistan_sohbet_acik"]
        out["open_conversations"] = acik
    return out
