"""Geri dönüşsüz dış yazım kapısı (v4.1 §5.4 "Kanca yerleşimi" son satırları).

Case yayını, bug yayını, codegen PR açma/birleştirme ve PO'ya Jira yorumu yazılmadan ÖNCE yalnız
TP DB'si sorgulanır (AP'ye gidilmez). Kapı şu durumlarda kapanır:

- (a) bu iş akışında/gereksinimde istisnasız, açık, yüksek ciddiyetli bir `guard_bulgu` varsa →
  `GateClosed('AP bulgusu: APG-…')` (her modda);
- (b) **koruma modundaki** bir politikada gereksinimin güncel kararı `denetlenmedi` ise ya da iş
  akışında `ai_call.ek.guard.decision = denetlenmedi` (koruma) kaydı varsa →
  `GateClosed('AP denetimi bekleniyor')`. Gözlem modunda yalnız (a).

Owner (TP `admin`) kapıyı tek iş için gerekçeyle açabilir: açılış append-only denetim zincirine
`guard.kapi_acildi` olarak yazılır ve kapı aynı `(eylem, nesne)` için bu kaydı arar. Jira etiketi
(K6) TP'nin kendi durum bildirimidir; bu kapıya takılmaz.
"""

from __future__ import annotations

import uuid
from typing import Final

from sqlalchemy import Connection, text

from tp_core.integrations.agent_probe.ap_kurulum import kurulum
from tp_core.integrations.agent_probe.guard import depo

EYLEMLER: Final = frozenset(
    {"case_yayini", "bug_yayini", "codegen_pr", "codegen_merge", "po_yorumu"}
)
ACILIS_OLAYI: Final = "guard.kapi_acildi"


class GuardKapisiKapali(Exception):
    """Kapı kapalı (iş akışları `GateClosed` / `PermanentJobError`'a çevirir)."""


def _acik_mi(conn: Connection, pid: str, eylem: str, nesne: str) -> bool:
    return bool(
        conn.execute(
            text(
                "SELECT 1 FROM audit_event WHERE project_id = :pid AND eylem = :e "
                "AND nesne = :n AND ozet ->> 'kapi' = :k LIMIT 1"
            ),
            {"pid": pid, "e": ACILIS_OLAYI, "n": nesne, "k": eylem},
        ).first()
    )


def _denetlenmedi_koruma(
    conn: Connection,
    pid: str,
    workflow_id: uuid.UUID | None,
    requirement_id: uuid.UUID | None,
    *,
    gereksinim_korumada: bool = True,
) -> bool:
    if requirement_id is not None and gereksinim_korumada:
        son = conn.execute(
            text(
                "SELECT decision, mode FROM guard_karar WHERE project_id = :pid "
                "AND requirement_id = :r ORDER BY olusturma DESC, id LIMIT 1"
            ),
            {"pid": pid, "r": requirement_id},
        ).first()
        if son is not None and son.decision == "denetlenmedi" and son.mode == "enforce":
            return True
    if workflow_id is not None:
        satir = conn.execute(
            text(
                "SELECT 1 FROM ai_call WHERE project_id = :pid AND workflow_id = :w "
                "AND ek -> 'guard' ->> 'decision' = 'denetlenmedi' "
                "AND ek -> 'guard' ->> 'mode' = 'enforce' LIMIT 1"
            ),
            {"pid": pid, "w": workflow_id},
        ).first()
        if satir is not None:
            return True
    return False


def kapi_engeli(
    conn: Connection,
    pid: str,
    *,
    eylem: str,
    nesne: str,
    workflow_id: uuid.UUID | None = None,
    requirement_id: uuid.UUID | None = None,
) -> str | None:
    """Kapı kapalıysa nedeni (kullanıcı metni), açıksa None. Yalnız TP DB'si okunur."""
    if eylem not in EYLEMLER:
        raise ValueError(f"bilinmeyen dış yazım eylemi: {eylem}")
    if workflow_id is None and requirement_id is None:
        return None
    if _acik_mi(conn, pid, eylem, nesne):
        return None
    cid = depo.acik_yuksek_bulgu(conn, pid, workflow_id=workflow_id, requirement_id=requirement_id)
    if cid:
        return f"AP bulgusu: {cid}"
    ap = kurulum(pid)
    korumada = ap.kanal_modu("tp.requirement_review") == "enforce"
    if ap.guard_acik and _denetlenmedi_koruma(
        conn, pid, workflow_id, requirement_id, gereksinim_korumada=korumada
    ):
        return "AP denetimi bekleniyor"
    return None


def kapiyi_ac(
    conn: Connection, pid: str, *, eylem: str, nesne: str, aktor: str, gerekce: str
) -> None:
    """Owner'ın tek iş için açışı (append-only denetim kaydı)."""
    from tp_core.audit.chain import append_audit

    if eylem not in EYLEMLER:
        raise ValueError(f"bilinmeyen dış yazım eylemi: {eylem}")
    gerekce = (gerekce or "").strip()
    if len(gerekce) < 10:
        raise ValueError("gerekçe en az 10 karakter olmalı")
    append_audit(
        conn,
        aktor,
        "guard.kapi_acildi",
        nesne,
        {"kapi": eylem, "gerekce": gerekce[:1000]},
        project_id=pid,
    )


def engel(
    *,
    eylem: str,
    nesne: str,
    workflow_id: uuid.UUID | None = None,
    requirement_id: uuid.UUID | None = None,
) -> str | None:
    """`kapi_engeli`'nin kendi bağlantısıyla, bağlamdaki proje için kısayolu."""
    from tp_core.db import get_engine
    from tp_core.proje.baglam import mevcut_pid

    pid = mevcut_pid()
    with get_engine().connect() as conn:
        return kapi_engeli(
            conn,
            pid,
            eylem=eylem,
            nesne=nesne,
            workflow_id=workflow_id,
            requirement_id=requirement_id,
        )
