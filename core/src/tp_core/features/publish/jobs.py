"""`publish.cases` ve `publish.xray_baglanti` işleri (core-worker): Jira/Xray kimlikleri yalnızca
burada."""

from __future__ import annotations

from typing import Any

from tp_core.db import get_engine
from tp_core.features.publish.service import (
    PUBLISH_JOB,
    XRAY_BAGLANTI_JOB,
    run_publish,
    run_xray_baglanti,
)
from tp_core.workflow.jobs import JobContext, job_handler


@job_handler(PUBLISH_JOB, max_deneme=3, zaman_asimi_s=600)
def publish_cases(ctx: JobContext) -> dict[str, Any]:
    return run_publish(ctx, get_engine())


@job_handler(XRAY_BAGLANTI_JOB, max_deneme=1, zaman_asimi_s=60)
def xray_baglanti(ctx: JobContext) -> dict[str, Any]:
    """B16: Xray kimlik doğrulama denemesi (yazma yok); kimlik yalnızca worker'da."""
    return run_xray_baglanti(ctx)
