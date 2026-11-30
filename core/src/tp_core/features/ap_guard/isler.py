"""AP Guard arka plan işlerinin mantığı (işleyiciler `jobs.py`'de kayıtlıdır).

- `guard.istisna_inceleme`: AP'de aynı `kaynak_hash` için istisna verildi → gereksinim yeniden
  incelenir (`flow.start_review`, sistem aktörüyle); içerik değiştiyse iş atlanır (yeni hash zaten
  yeni denetimdir). İdempotensi `(project_id, kaynak_hash, check_id)`.
- `guard.telafi`: AP'ye ulaşılamadığı için `denetlenmedi` yazılan karar (`guard_karar`), içerik
  değişmediyse aynı içerikle yeniden gönderilir. `degraded` yanıt tam değerlendirme değildir: karar
  yazılmaz, iş yeniden dener (kod-tur2 Ö2; AP eksik katmanları arka planda tamamlar, sonraki deneme
  önbellekten alır). Bağlayıcı modda `block` dönerse Jira etiketi kuyruğa girer; dış yazım kapısı
  (`kapi` (c)) son kararı okuyarak yayını kapatır (E1). Karar satırı başına aynı anda tek iş, en çok
  4 deneme, üstel geri çekilme (60 sn → 120 → 240). Sonuç yeni `guard_karar` satırıdır. Başarısız
  biten telafi kalıcı değildir (kod-tur1 Ö2): idempotency anahtarı saatlik "dalga" taşır; son 1
  saatte işi olmayan adaylar en eskiden başlayarak yeniden kuyruğa girer (kalıcı başarısızlar
  yenilerin önünü kesmez).
- `guard.jira_etiket`: `jira_etiketi.py`.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.audit.chain import append_audit
from tp_core.workflow.jobs import enqueue

log = logging.getLogger(__name__)

JOB_ISTISNA: Final = "guard.istisna_inceleme"
JOB_TELAFI: Final = "guard.telafi"
TELAFI_DENEME: Final = 4
TELAFI_PARTI: Final = 50


def istisna_incelemesi_kuyruga(
    conn: Connection, requirement_id: uuid.UUID, kaynak_hash: str, check_id: str
) -> uuid.UUID:
    return enqueue(
        conn,
        JOB_ISTISNA,
        {"requirement_id": str(requirement_id), "kaynak_hash": kaynak_hash, "check_id": check_id},
        idempotency_key=f"guard-istisna:{kaynak_hash}:{check_id}",
    )


def telafi_adaylari(conn: Connection, pid: str) -> list[dict[str, Any]]:
    """(gereksinim, hash) başına son kararı `denetlenmedi` olan satırlar; bekleyen ya da son 1
    saatte denenmiş telafisi olanlar atlanır; en eski karar önce."""
    rows = conn.execute(
        text(
            "SELECT id, requirement_id, kaynak_hash, system FROM ("
            "SELECT DISTINCT ON (requirement_id, kaynak_hash) id, requirement_id, kaynak_hash, "
            "system, decision, olusturma FROM guard_karar WHERE project_id = :pid "
            "AND requirement_id IS NOT NULL "
            "ORDER BY requirement_id, kaynak_hash, olusturma DESC, id) son "
            "WHERE decision = 'denetlenmedi' AND NOT EXISTS (SELECT 1 FROM job j "
            "WHERE j.project_id = :pid AND j.tur = :t AND j.yuk ->> 'karar_id' = son.id::text "
            "AND (j.durum IN ('queued', 'running', 'retry') "
            "OR j.guncelleme > now() - interval '1 hour')) "
            "ORDER BY son.olusturma, son.id LIMIT :n"
        ),
        {"pid": pid, "n": TELAFI_PARTI, "t": JOB_TELAFI},
    ).mappings()
    return [dict(r) for r in rows]


def telafileri_kuyruga(conn: Connection, pid: str) -> int:
    import time

    dalga = int(time.time() // 3600)  # saatlik yeniden deneme dalgası
    n = 0
    for a in telafi_adaylari(conn, pid):
        enqueue(
            conn,
            JOB_TELAFI,
            {
                "karar_id": str(a["id"]),
                "requirement_id": str(a["requirement_id"]),
                "kaynak_hash": a["kaynak_hash"],
                "system": a["system"],
            },
            idempotency_key=f"guard-telafi:{a['id']}:{dalga}",
        )
        n += 1
    return n


def telafi(yuk: dict[str, Any], *, son_deneme: bool) -> dict[str, Any]:
    """Telafi denemesi. AP hâlâ erişilemezse `RuntimeError` (kuyruk geri çekilmeyle yeniden dener;
    son denemede iş `failed` olur, karar `denetlenmedi` kalır)."""
    from tp_core.db import get_engine
    from tp_core.integrations.agent_probe.ap_kurulum import kurulum
    from tp_core.integrations.agent_probe.guard import depo, motor
    from tp_core.integrations.agent_probe.guard.segmentler import requirement_istegi
    from tp_core.models import Requirement, session_scope
    from tp_core.proje import mevcut_pid

    pid = mevcut_pid()
    rid = uuid.UUID(str(yuk["requirement_id"]))
    with session_scope() as s:
        req = s.get(Requirement, rid)
        if req is None or req.kaynak_hash != yuk["kaynak_hash"]:
            return {"durum": "atlandi", "neden": "icerik_degisti"}
        istek = requirement_istegi(
            pid, req, system=str(yuk.get("system") or "tp.requirement_review")
        )
    ap = kurulum(pid)
    sonuc = motor.guard_check(istek, ap=ap)
    if sonuc.kip != "http":
        return {"durum": "atlandi", "neden": f"kip_{sonuc.kip}"}
    if sonuc.erisilemedi:
        raise RuntimeError(
            f"AP yanıtı eksik ({sonuc.degraded}) (telafi)"
            if sonuc.degraded
            else "AP erişilemedi (telafi)"
        )
    if (
        sonuc.karar.kaynak == "ap"
        and sonuc.karar.degraded
        and sonuc.karar.decision not in motor.SIKI_KARARLAR
    ):
        # Gözlemde de degraded tam değerlendirme sayılmaz: kapıyı/rozeti açan satır yazılmaz.
        # Sıkı karar (`block`/`redact`) degraded olsa da yazılır (kod-tur3 Y3-E1).
        raise RuntimeError(f"AP yanıtı eksik ({sonuc.karar.degraded_reason}) (telafi)")
    from tp_core.integrations.agent_probe.guard.kip import baglayici

    engel = baglayici(sonuc.karar.mode) and sonuc.karar.decision == "block"
    with get_engine().begin() as conn:
        depo.karar_yaz(
            conn,
            pid,
            requirement_id=rid,
            kaynak_hash=yuk["kaynak_hash"],
            system=istek.system,
            karar=sonuc.karar,
        )
        append_audit(
            conn,
            "agent-probe",
            "guard.karar",
            f"requirement:{rid}",
            {
                "check_id": sonuc.karar.check_id,
                "decision": sonuc.karar.decision,
                "mode": sonuc.karar.mode,
                "neden": "telafi",
            },
            project_id=pid,
        )
        if engel and not depo.istisna_gecerli(
            conn, pid, yuk["kaynak_hash"], conn.execute(text("SELECT now()")).scalar_one()
        ):
            from tp_core.features.ap_guard.jira_etiketi import etiket_kuyruga

            try:
                with conn.begin_nested():
                    etiket_kuyruga(
                        conn, pid, rid, yuk["kaynak_hash"], sonuc.karar.check_id, kaldir=False
                    )
            except Exception as exc:  # etiket durum bildirimidir; kararı etkilemez
                log.warning("telafi Jira etiketi kuyruğa alınamadı (%s): %s", rid, exc)
    return {"durum": "tamam", "decision": sonuc.karar.decision, "check_id": sonuc.karar.check_id}


def istisna_incelemesi(yuk: dict[str, Any]) -> dict[str, Any]:
    from tp_core.features.ap_guard.jira_etiketi import etiket_kuyruga
    from tp_core.features.requirements import flow
    from tp_core.models import Requirement, session_scope
    from tp_core.proje import mevcut_pid
    from tp_core.workflow.service import SYSTEM

    rid = uuid.UUID(str(yuk["requirement_id"]))
    with session_scope() as s:
        req = s.get(Requirement, rid, with_for_update=True)
        if req is None or req.kaynak_hash != yuk["kaynak_hash"]:
            return {"durum": "atlandi", "neden": "icerik_degisti"}
        etiket_kuyruga(
            s.connection(),
            mevcut_pid(),
            rid,
            req.kaynak_hash,
            str(yuk.get("check_id") or ""),
            kaldir=True,
        )
        if req.durum not in ("new", "failed"):
            return {"durum": "atlandi", "neden": f"durum_{req.durum}"}
        try:
            basladi = flow.start_review(s, req, SYSTEM)
        except flow.FlowError as exc:
            return {"durum": "atlandi", "neden": str(exc)[:200]}
        return {"durum": "basladi", "job_id": str(basladi.job_id)}
