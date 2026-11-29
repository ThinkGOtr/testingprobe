"""AP Guard işleri (core-worker; `discover()` yükler).

- `guard.mirror` (periyodik, proje başına tek bekleyen iş): eskime + outbox boşaltma + feed
  (`mirror.tur`) + telafi adaylarını kuyruğa koyma. Kendini `TP_AP_MIRROR_S` (vars. 60; 0 =
  kapalı) sonrasına yeniden planlar; hata zinciri koparmaz.
- `guard.telafi`, `guard.istisna_inceleme` (`isler.py`), `guard.jira_etiket` (`jira_etiketi.py`).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.db import get_engine
from tp_core.features.ap_guard import isler, jira_etiketi, mirror
from tp_core.features.ci.projeler import her_projede
from tp_core.proje import mevcut_pid, pid_param
from tp_core.proje.ayar import ayar_int
from tp_core.workflow import jobs as jobq
from tp_core.workflow.jobs import JobContext, PermanentJobError, job_handler

log = logging.getLogger(__name__)

JOB_MIRROR: Final = "guard.mirror"
VARSAYILAN_PERIYOT_S: Final = 60


def periyot_s() -> int:
    return max(0, ayar_int("TP_AP_MIRROR_S", VARSAYILAN_PERIYOT_S))


def ensure_mirror(conn: Connection, *, gecikme_s: float = 0.0) -> uuid.UUID | None:
    """Bağlamdaki projede bekleyen `guard.mirror` yoksa ekler (tek bekleyen iş)."""
    if periyot_s() <= 0:
        return None
    jobq.idempotency_lock(conn, JOB_MIRROR)
    bekleyen = conn.execute(
        text(
            "SELECT id FROM job WHERE project_id = :pid AND tur = :t "
            "AND durum IN ('queued', 'retry') LIMIT 1"
        ),
        pid_param(t=JOB_MIRROR),
    ).scalar_one_or_none()
    if bekleyen is not None:
        return None
    zaman = datetime.now(UTC) + timedelta(seconds=gecikme_s) if gecikme_s > 0 else None
    return jobq.enqueue(conn, JOB_MIRROR, {}, run_after=zaman)


def _eski_isleri_sil(conn: Connection) -> None:
    conn.execute(
        text(
            "DELETE FROM job WHERE tur = :t AND project_id = :pid "
            "AND durum IN ('done', 'failed', 'cancelled') "
            "AND COALESCE(bitis, guncelleme) < now() - interval '1 hour'"
        ),
        pid_param(t=JOB_MIRROR),
    )


@job_handler(JOB_MIRROR, max_deneme=1, zaman_asimi_s=300, periyodik=True)
def guard_mirror(_ctx: JobContext) -> dict[str, Any]:
    engine = get_engine()
    try:
        sonuc = mirror.tur(engine, mevcut_pid())
        if sonuc.kip == "http":
            with engine.begin() as conn:
                n = isler.telafileri_kuyruga(conn, mevcut_pid())
                if n:
                    sonuc.notlar.append(f"telafi:{n}")
        return sonuc.ozet()
    finally:
        with engine.begin() as conn:
            _eski_isleri_sil(conn)
            ensure_mirror(conn, gecikme_s=periyot_s())


@job_handler(
    isler.JOB_TELAFI,
    max_deneme=isler.TELAFI_DENEME,
    backoff_s=60.0,
    max_backoff_s=900.0,
    zaman_asimi_s=120,
)
def guard_telafi(ctx: JobContext) -> dict[str, Any]:
    return isler.telafi(dict(ctx.yuk or {}), son_deneme=ctx.son_deneme)


@job_handler(isler.JOB_ISTISNA, max_deneme=3, zaman_asimi_s=120)
def guard_istisna_inceleme(ctx: JobContext) -> dict[str, Any]:
    return isler.istisna_incelemesi(dict(ctx.yuk or {}))


@job_handler(jira_etiketi.JOB_JIRA_ETIKET, max_deneme=4, backoff_s=30.0, zaman_asimi_s=120)
def guard_jira_etiket(ctx: JobContext) -> dict[str, Any]:
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum
    from tp_core.models import Requirement, session_scope

    yuk = dict(ctx.yuk or {})
    try:
        rid = uuid.UUID(str(yuk["requirement_id"]))
    except (KeyError, ValueError) as exc:
        raise PermanentJobError("iş yükünde requirement_id yok") from exc
    kaldir = bool(yuk.get("kaldir"))
    pid = mevcut_pid()
    with session_scope() as s:
        req = s.get(Requirement, rid)
        anahtar = req.jira_key if req is not None else None
        onceki = jira_etiketi.etiket_acik_mi(s.connection(), pid, str(rid)) if kaldir else None
    if not anahtar:
        return {"durum": "atlandi", "neden": "jira_anahtari_yok"}
    if kaldir:
        if onceki is None:
            return {"durum": "atlandi", "neden": "etiket_eklenmemis"}
    elif kurulum(pid).kanal_modu("tp.requirement_review") != "enforce":
        # Gözlem kararları Jira'ya hiç yansımaz (K6).
        return {"durum": "atlandi", "neden": "koruma_modu_degil"}
    jira_etiketi.uygula(
        jira_etiketi.jira_saglayici(), anahtar, kaldir=kaldir, check_id=yuk.get("check_id")
    )
    return {"durum": "kaldirildi" if kaldir else "eklendi", "jira_key": anahtar}


def _acilis(conn: Connection) -> None:
    ensure_mirror(conn)


def on_worker_start(conn: Connection) -> None:
    """Açılışta her aktif projede `guard.mirror` zinciri kurulur."""
    her_projede(conn, _acilis)
