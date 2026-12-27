"""`cases.generate`, `cases.deepen` ve `cases.manual_assist` işleri (core-worker): model geçidiyle
case üretimi, derinleştirme (011 P5/P6) ve elle case formunun asistan yardımı (015; hiçbir şey
kaydetmez)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import Connection
from sqlalchemy.orm import Session

from tp_core.db import get_engine
from tp_core.features.cases import denetim_akisi, review
from tp_core.features.cases.deepen import DEEPEN_JOB, run_deepening
from tp_core.features.cases.manuel_yardim import YARDIM_JOB, run_assist
from tp_core.features.cases.service import GEN_JOB, run_generation, sweep_stuck_generations
from tp_core.workflow.jobs import JobContext, job_handler

log = logging.getLogger(__name__)


@job_handler(GEN_JOB, max_deneme=2, zaman_asimi_s=900)
def generate_cases(ctx: JobContext) -> dict[str, Any]:
    return run_generation(ctx, get_engine())


@job_handler(review.REVIEW_JOB, max_deneme=2, zaman_asimi_s=600)
def review_cases(ctx: JobContext) -> dict[str, Any]:
    """P8 review (tavsiye; hata gereksinimi etkilemez)."""
    return review.run_review(ctx, get_engine())


@job_handler(denetim_akisi.AUDIT_JOB, max_deneme=2, zaman_asimi_s=900)
def audit_cases(ctx: JobContext) -> dict[str, Any]:
    """P9 denetim (Agent Probe portu; hata = karar yok, kapı kapalı)."""
    return denetim_akisi.run_audit(ctx, get_engine())


@job_handler(DEEPEN_JOB, max_deneme=2, zaman_asimi_s=900)
def deepen_cases(ctx: JobContext) -> dict[str, Any]:
    return run_deepening(ctx, get_engine())


# 015 Ş3: kullanıcı sonucu yoklar; amaç zaman aşımı (models.yaml `case_manual_assist`) + pay.
@job_handler(YARDIM_JOB, max_deneme=2, zaman_asimi_s=600)
def manual_assist(ctx: JobContext) -> dict[str, Any]:
    return run_assist(ctx, get_engine())


def on_worker_start(conn: Connection) -> None:
    """Worker açılışı: iş dışı çöküşle (`release_orphans`) `generating`'de kalanları `failed` yap;
    işi ölmüş review/denetim satırlarını kapat.

    Asıl kurtarma `start_generation`'dadır (yeniden başlatmada); bu tarama portalda takılı
    görünmesini de önler.
    """
    with Session(bind=conn, join_transaction_mode="rollback_only") as session:
        n = sweep_stuck_generations(session)
        k = sweep_stuck_quality(session)
        session.commit()
    if n:
        log.info("generating'de kalan %d gereksinim failed'a alındı", n)
    if k:
        log.info("işi yarıda kalan %d review/denetim satırı hata'ya alındı", k)


def sweep_stuck_quality(session: Session) -> int:
    """İşi iş dışında ölmüş (`reap_stale`/`release_orphans`/zaman aşımı) `bekliyor` review ve
    denetim satırlarını `hata` yapar (011 D1 #1). Açılışta ve periyodik süpürmede
    (`requirements.flow.run_po_poll`) koşar; satırlar zaten kilit sayılmaz (`bekleyen_satir`)."""
    return review.close_stuck_reviews(session) + denetim_akisi.close_stuck_audits(session)
