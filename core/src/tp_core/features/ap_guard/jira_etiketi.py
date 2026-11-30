"""Engellenen story için Jira etiketi ve nötr yorum (K6, v4.1 §5.4 "Jira etiketi").

- **Yalnız Koruma modunda ve iş engellendiğinde** eklenir (`modes["tp.requirement_review"] =
  enforce`). Gözlem kararları Jira'ya hiç yansımaz.
- TP projenin Jira yazma (bot) kimliğiyle `tp-guvenlik-kontrolu` etiketini ekler ve tek bir nötr
  yorum yazar; yorumda kanıt, karakter aralığı, dedektör adı ya da politika bilgisi YOKTUR.
- Engel kalkınca (içerik düzeltildi ya da istisna verildi) etiket kaldırılır ve "Kontrol
  tamamlandı" yorumu yazılır — yalnız daha önce eklenmişse.
- (a) Etiket ve TP'nin kendi yorumları içerik hash'ine girmez: `requirement.kaynak_hash`
  yalnız `{baslik, aciklama, kabul_kriterleri}` üzerindedir (`content.py`); bot yorumları PO
  cevabı sayılmaz (`TP_JIRA_BOT_ACCOUNT_IDS` + yazma kimliği süzgeci, `integrations/jira.py`).
  Bu yüzden etiket yeni denetim döngüsü tetiklemez.
- (b) İdempotent: `(eylem, kaynak_hash, check_id, çevrim)` başına tek iş (job idempotency
  anahtarı; çevrim = karşı yöndeki iş sayısı, engel→kaldırma→engel döngüsü etiketi geri getirir).
- (c) Jira yazma hatası işi etkilemez; `guard.jira_etiket` işi 4 kez dener.
- (d) TP'nin kendi durum bildirimidir; dış yazım kapısına takılmaz.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.workflow.jobs import enqueue

ETIKET: Final = "tp-guvenlik-kontrolu"
JOB_JIRA_ETIKET: Final = "guard.jira_etiket"


def _no(check_id: str | None) -> str:
    return (check_id or "")[-8:] or "—"


def engel_yorumu(check_id: str | None) -> str:
    return (
        "Testing Probe bu story'yi güvenlik kontrolü nedeniyle beklemeye aldı. Ayrıntı ve sonraki "
        f"adım: Testing Probe › İşlerim (olay no …{_no(check_id)})."
    )


def tamam_yorumu(check_id: str | None) -> str:
    return f"Kontrol tamamlandı. Testing Probe incelemeye devam ediyor (olay no …{_no(check_id)})."


def _anahtar(kaldir: bool, kaynak_hash: str, check_id: str | None, cevrim: int = 0) -> str:
    """`cevrim`: bu gereksinim için daha önce kuyruğa girmiş KARŞI yöndeki iş sayısı. Engel →
    kaldırma → yeniden engel döngüsünde her yön yeni bir anahtar alır (QA Ö-20: aynı
    `(kaynak_hash, check_id)` ile ikinci engel etiketi geri getirmiyordu); aynı yönde yinelenen
    çağrılar bir çevrim içinde tekil kalır."""
    yon = "kaldir" if kaldir else "ekle"
    return f"guard-jira:{yon}:{kaynak_hash}:{check_id or '-'}:{cevrim}"


def _cevrim(conn: Connection, pid: str, requirement_id: uuid.UUID, kaldir: bool) -> int:
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM job WHERE project_id = :pid AND tur = :t "
                "AND (yuk ->> 'requirement_id') = :r "
                "AND COALESCE((yuk ->> 'kaldir')::boolean, false) = :karsi"
            ),
            {"pid": pid, "t": JOB_JIRA_ETIKET, "r": str(requirement_id), "karsi": not kaldir},
        ).scalar_one()
    )


def etiket_kuyruga(
    conn: Connection,
    pid: str,
    requirement_id: uuid.UUID,
    kaynak_hash: str,
    check_id: str | None,
    kaldir: bool,
) -> uuid.UUID:
    """A1 kancası çağırır: engelde `kaldir=False`, engel kalkınca `kaldir=True`.

    Çağıranın işleminde kuyruğa ekler; mod/önceki ekleme denetimi iş anında yapılır."""
    return enqueue(
        conn,
        JOB_JIRA_ETIKET,
        {
            "requirement_id": str(requirement_id),
            "kaynak_hash": kaynak_hash,
            "check_id": check_id,
            "kaldir": bool(kaldir),
        },
        idempotency_key=_anahtar(
            kaldir, kaynak_hash, check_id, _cevrim(conn, pid, requirement_id, kaldir)
        ),
        project_id=pid,
    )


def eklendi_mi(conn: Connection, pid: str, requirement_id: str) -> str | None:
    """Bu gereksinim için tamamlanmış bir ekleme işi var mı (varsa `check_id`)."""
    return conn.execute(
        text(
            "SELECT yuk ->> 'check_id' FROM job WHERE project_id = :pid AND tur = :t "
            "AND durum = 'done' AND (yuk ->> 'requirement_id') = :r "
            "AND COALESCE((yuk ->> 'kaldir')::boolean, false) = false "
            "AND (sonuc ->> 'durum') = 'eklendi' ORDER BY bitis DESC LIMIT 1"
        ),
        {"pid": pid, "t": JOB_JIRA_ETIKET, "r": requirement_id},
    ).scalar()


def etiket_acik_mi(conn: Connection, pid: str, requirement_id: str) -> str | None:
    """Son tamamlanan etiket işlemi ekleme mi (etiket hâlâ duruyor mu)? Öyleyse `check_id`.
    Engel kalkınca kaldırma yalnız bu durumda kuyruğa alınır (yinelenen "Kontrol tamamlandı"
    yorumu yazılmaz)."""
    r = conn.execute(
        text(
            "SELECT COALESCE((yuk ->> 'kaldir')::boolean, false) AS kaldir, "
            "yuk ->> 'check_id' AS check_id FROM job WHERE project_id = :pid AND tur = :t "
            "AND durum = 'done' AND (yuk ->> 'requirement_id') = :r "
            "AND (sonuc ->> 'durum') IN ('eklendi', 'kaldirildi') ORDER BY bitis DESC LIMIT 1"
        ),
        {"pid": pid, "t": JOB_JIRA_ETIKET, "r": requirement_id},
    ).first()
    if r is None or r.kaldir:
        return None
    return r.check_id or ""


def uygula(
    jira: Any,
    jira_key: str,
    *,
    kaldir: bool,
    check_id: str | None,
) -> None:
    if kaldir:
        jira.remove_labels(jira_key, [ETIKET])
        jira.add_comment(jira_key, tamam_yorumu(check_id))
    else:
        jira.add_labels(jira_key, [ETIKET])
        jira.add_comment(jira_key, engel_yorumu(check_id))


def _varsayilan_jira() -> Any:
    from tp_core.proje import istemciler

    return istemciler.jira()


jira_saglayici: Callable[[], Any] = _varsayilan_jira
