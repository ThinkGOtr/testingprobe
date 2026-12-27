"""Defect adayının insan kararıyla kapanıp kapanmadığı: tek kural (Kontrol Kulesi + script listesi).

Tur 3 (Kule kısmen): Kule'nin "Açık defect adayı" kutusu bu kuralı kullanıyordu, ama pass@1 notu,
platform dağılımı tablosu ve Kod üretimi › Dikkat gerekenler ham `engel_turu`/`yerel_sinif`'e
bakıyordu; Jira'ya bağlanmış (TPD-1 → TPD-5) aday bir yerde 0, başka yerde 1 görünüyordu. Tüm
yerler artık bu modülü kullanır:

- Karar adayın **en son** triage kaydına göre verilir (kırma koşusu dışı; `failure_ek.script_id`
  ya da `script.failure_id`).
- O kaydın bug taslağı yayınlandıysa (yeni bug açıldı ya da mevcut bug'a **bağlandı**: ikisi de
  `published`) ve yayın Jira'da silinmediyse, ya da taslak reddedildiyse (`dismissed`: "bug
  değil") aday kapanmıştır.
- Taslak yoksa, karar bekliyorsa ya da daha yeni bir kayıt kararsızsa aday açıktır.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from tp_core.models import BugDraft, Failure, Run
from tp_core.models.bugs_feature import BugDraftEk


def kirma_degil() -> Any:
    """Kırma koşusu (break_verify / break_campaign) dışı koşular (Kule `_kirma_degil` ile aynı)."""
    return and_(
        Run.tetik != "break_verify",
        or_(
            Run.ortam["break_campaign"].astext.is_(None),
            Run.ortam["break_campaign"].astext != "true",
        ),
    )


def defect_ele_alindi(session: Session, script_id: uuid.UUID, failure_id: Any) -> bool:
    """Defect adayı insan kararıyla kapandı mı (modül belgesindeki kural)."""
    from tp_core.models.triage_feature import FailureEk

    kosul = Failure.id.in_(select(FailureEk.failure_id).where(FailureEk.script_id == script_id))
    if failure_id is not None:
        kosul = or_(kosul, Failure.id == failure_id)
    son = session.scalars(
        select(Failure.id)
        .join(Run, Run.id == Failure.run_id)
        .where(kosul, kirma_degil())
        .order_by(Failure.olusturma.desc(), Failure.id.desc())
        .limit(1)
    ).first()
    if son is None:
        return False
    for durum, yayin in session.execute(
        select(BugDraft.durum, BugDraftEk.yayin)
        .outerjoin(BugDraftEk, BugDraftEk.bug_draft_id == BugDraft.id)
        .where(BugDraft.failure_id == son, BugDraft.durum.in_(("published", "dismissed")))
    ).all():
        if durum == "dismissed" or not (yayin or {}).get("jira_silindi"):
            return True
    return False


def ele_alinanlar(session: Session, adaylar: Iterable[tuple[uuid.UUID, Any]]) -> set[uuid.UUID]:
    """(script_id, failure_id) çiftlerinden insan kararıyla kapanmış defect adaylarının
    script id'leri."""
    return {sid for sid, fid in adaylar if defect_ele_alindi(session, sid, fid)}
