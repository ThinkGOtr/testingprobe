"""Geri dönüşsüz dış yazım kapısı (v4.1 §5.4 "Kanca yerleşimi" son satırları).

Case yayını, bug yayını, codegen PR açma/birleştirme ve PO'ya Jira yorumu yazılmadan ÖNCE yalnız
TP DB'si sorgulanır (AP'ye gidilmez). Kapı şu durumlarda kapanır:

- (a) bu iş akışında/gereksinimde geçerli istisnası olmayan (verilmiş, geri alınmamış, süresi
  dolmamış), BAĞLAYICI moddaki yüksek ciddiyetli bir `guard_bulgu` varsa →
  `GateClosed('AP bulgusu: APG-…')` ya da Temel paket bulgusunda `'Güvenlik bulgusu (Temel)'`.
  **Gözlem modu TP'yi asla bloklamaz:** gözlem (`shadow`) bulguları kapıyı kapatmaz; portalda
  yalnız bilgi satırı görünür (spec §5.4 çelişkisi bu yönde çözüldü, kod-tur1).
- (b) **koruma modundaki** bir politikada gereksinimin güncel kararı `denetlenmedi` ise ya da iş
  akışında `ai_call.ek.guard.decision = denetlenmedi` (koruma) kaydı varsa →
  `GateClosed('AP denetimi bekleniyor')`.

Owner (TP `admin`) kapıyı **tek iş için** gerekçeyle açabilir (kod-tur1 Ö4): açılış append-only
denetim zincirine `guard.kapi_acildi` olarak yazılır. Açılış (i) `ACILIS_TTL` içinde geçerlidir,
(ii) yalnız açılış anındaki bulguları kapsar (sonra oluşan yüksek bulgu kapıyı yeniden kapatır),
(iii) ilk kullanımda tüketilir (`guard.kapi_tuketildi`, açılışın denetim kimliğiyle). Jira
etiketi (K6) TP'nin kendi durum bildirimidir; bu kapıya takılmaz.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import Connection, text

from tp_core.integrations.agent_probe.ap_kurulum import kurulum
from tp_core.integrations.agent_probe.guard import depo

EYLEMLER: Final = frozenset(
    {"case_yayini", "bug_yayini", "codegen_pr", "codegen_merge", "po_yorumu"}
)
ACILIS_OLAYI: Final = "guard.kapi_acildi"
TUKETIM_OLAYI: Final = "guard.kapi_tuketildi"
ACILIS_TTL: Final = timedelta(hours=24)


class GuardKapisiKapali(Exception):
    """Kapı kapalı (iş akışları `GateClosed` / `PermanentJobError`'a çevirir)."""


def _acilis(conn: Connection, pid: str, eylem: str, nesne: str) -> tuple[int, datetime] | None:
    """`(eylem, nesne)` için tüketilmemiş, süresi dolmamış son açılış (denetim kimliği, zaman)."""
    r = conn.execute(
        text(
            "SELECT a.id, a.zaman FROM audit_event a WHERE a.project_id = :pid AND a.eylem = :e "
            "AND a.nesne = :n AND a.ozet ->> 'kapi' = :k AND a.zaman > now() - :ttl "
            "AND NOT EXISTS (SELECT 1 FROM audit_event t WHERE t.project_id = a.project_id "
            "AND t.eylem = :te AND t.nesne = a.nesne AND t.ozet ->> 'acilis' = a.id::text) "
            "ORDER BY a.zaman DESC LIMIT 1"
        ),
        {
            "pid": pid,
            "e": ACILIS_OLAYI,
            "te": TUKETIM_OLAYI,
            "n": nesne,
            "k": eylem,
            "ttl": ACILIS_TTL,
        },
    ).first()
    return (r[0], r[1]) if r else None


def _tuket(conn: Connection, pid: str, eylem: str, nesne: str, acilis_id: int) -> None:
    from tp_core.audit.chain import append_audit

    append_audit(
        conn,
        "system",
        TUKETIM_OLAYI,
        nesne,
        {"kapi": eylem, "acilis": str(acilis_id)},
        project_id=pid,
    )


def _bulgu_metni(cid: str) -> str:
    return "Güvenlik bulgusu (Temel)" if cid == "T0" else f"AP bulgusu: {cid}"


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
    tuket: bool = False,
) -> str | None:
    """Kapı kapalıysa nedeni (kullanıcı metni), açıksa None. Yalnız TP DB'si okunur.
    `tuket=True`: owner açışı kullanılırsa tüketim kaydı aynı `conn` ile yazılır (tek iş)."""
    if eylem not in EYLEMLER:
        raise ValueError(f"bilinmeyen dış yazım eylemi: {eylem}")
    if workflow_id is None and requirement_id is None:
        return None
    acilis = _acilis(conn, pid, eylem, nesne)
    cid = depo.acik_yuksek_bulgu(
        conn,
        pid,
        workflow_id=workflow_id,
        requirement_id=requirement_id,
        sonra=acilis[1] if acilis else None,
    )
    if cid:
        return _bulgu_metni(cid)
    if acilis is not None:
        if tuket:
            _tuket(conn, pid, eylem, nesne, acilis[0])
        return None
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
    """Owner'ın tek iş için açışı (append-only denetim kaydı; TTL + ilk kullanımda tüketilir)."""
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
    with get_engine().begin() as conn:
        return kapi_engeli(
            conn,
            pid,
            eylem=eylem,
            nesne=nesne,
            workflow_id=workflow_id,
            requirement_id=requirement_id,
            tuket=True,
        )
