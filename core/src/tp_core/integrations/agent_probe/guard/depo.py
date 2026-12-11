"""Append-only `guard_*` tabloları (0053) için okuma/yazma — ham SQL, proje parametreli.

Hiçbir işlev UPDATE/DELETE yapmaz (`tp_app` yetkisi de yoktur). "Son durum" her zaman son satırdır.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.ports import GuardDecision

KARAR_GECERLILIK_S: Final = 24 * 3600  # satır 24 saatten eskiyse AP'ye yeniden gidilir
YUKSEK: Final = ("high", "critical")


def _j(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


@dataclass(frozen=True)
class KararSatiri:
    id: uuid.UUID
    requirement_id: uuid.UUID | None
    kaynak_hash: str
    system: str
    check_id: str | None
    decision: str
    mode: str
    policy_version: str | None
    kaynak: str
    bulgular: list[Any]
    degraded: bool
    olusturma: datetime

    @property
    def kisa_no(self) -> str | None:
        return self.check_id[-8:] if self.check_id else None


def karar_yaz(
    conn: Connection,
    pid: str,
    *,
    requirement_id: uuid.UUID | None,
    kaynak_hash: str,
    system: str,
    karar: GuardDecision | None,
    decision: str | None = None,
    mode: str | None = None,
) -> uuid.UUID:
    """`karar=None` ise `decision` (ör. `denetlenmedi`) ve `mode` açıkça verilir."""
    if karar is None and (decision is None or mode is None):
        raise ValueError("karar ya da (decision, mode) gerekli")
    row_id = uuid.uuid4()
    bulgular = [f.model_dump(exclude_none=True) for f in (karar.findings if karar else [])]
    conn.execute(
        text(
            "INSERT INTO guard_karar (id, project_id, requirement_id, kaynak_hash, system, "
            "check_id, decision, mode, policy_version, kaynak, bulgular, degraded, olusturma) "
            "VALUES "
            "(:id, :pid, :rid, :h, :s, :c, :d, :m, :pv, :k, CAST(:b AS jsonb), :dg, "
            "clock_timestamp())"
        ),
        {
            "id": row_id,
            "pid": pid,
            "rid": requirement_id,
            "h": kaynak_hash,
            "s": system,
            "c": karar.check_id if karar else None,
            "d": decision or (karar.decision if karar else None),
            "m": mode or (karar.mode if karar else None),
            "pv": karar.policy_version if karar else None,
            "k": karar.kaynak if karar else "tp-t0",
            "b": _j(bulgular),
            "dg": bool(karar.degraded) if karar else False,
        },
    )
    return row_id


_KARAR_KOLON: Final = (
    "id, requirement_id, kaynak_hash, system, check_id, decision, mode, policy_version, kaynak, "
    "bulgular, degraded, olusturma"
)


def _satir(r: Mapping[str, Any]) -> KararSatiri:
    return KararSatiri(**{k: r[k] for k in KararSatiri.__dataclass_fields__})


def son_karar(
    conn: Connection, pid: str, requirement_id: uuid.UUID, kaynak_hash: str | None = None
) -> KararSatiri | None:
    """`(project_id, requirement_id, kaynak_hash)` son satırı (hash verilmezse herhangi)."""
    kosul = "AND kaynak_hash = :h" if kaynak_hash is not None else ""
    r = (
        conn.execute(
            text(
                f"SELECT {_KARAR_KOLON} FROM guard_karar WHERE project_id = :pid "
                f"AND requirement_id = :rid {kosul} ORDER BY olusturma DESC, id LIMIT 1"
            ),
            {"pid": pid, "rid": requirement_id, "h": kaynak_hash},
        )
        .mappings()
        .first()
    )
    return _satir(r) if r else None


def istisna_gecerli(conn: Connection, pid: str, kaynak_hash: str, simdi: datetime) -> str | None:
    """Bu `kaynak_hash` için geçerli (kaldırılmamış, süresi dolmamış) istisnanın kimliği."""
    r = conn.execute(
        text(
            "SELECT g.exception_id FROM guard_istisna g WHERE g.project_id = :pid "
            "AND g.kaynak_hash = :h AND g.olay = 'granted' "
            "AND (g.son_gecerlilik IS NULL OR g.son_gecerlilik > :t) "
            "AND NOT EXISTS (SELECT 1 FROM guard_istisna r WHERE r.project_id = g.project_id "
            "AND r.exception_id = g.exception_id AND r.olay = 'revoked') "
            "ORDER BY g.olusturma DESC LIMIT 1"
        ),
        {"pid": pid, "h": kaynak_hash, "t": simdi},
    ).scalar()
    return r


def istisna_yaz(
    conn: Connection,
    pid: str,
    *,
    exception_id: str,
    check_id: str,
    kaynak_hash: str,
    olay: str,
    veren: str | None = None,
    gerekce: str | None = None,
    son_gecerlilik: datetime | None = None,
    feed_seq: str | None = None,
) -> bool:
    """Tekil `(project_id, exception_id, olay)`; tekrar eden olay yok sayılır (False)."""
    n = conn.execute(
        text(
            "INSERT INTO guard_istisna (project_id, exception_id, check_id, kaynak_hash, olay, "
            "veren, gerekce, son_gecerlilik, feed_seq) VALUES (:pid, :e, :c, :h, :o, :v, :g, :s, "
            ":f) ON CONFLICT ON CONSTRAINT guard_istisna_olay_uq DO NOTHING"
        ),
        {
            "pid": pid,
            "e": exception_id,
            "c": check_id,
            "h": kaynak_hash,
            "o": olay,
            "v": veren,
            "g": gerekce,
            "s": son_gecerlilik,
            "f": feed_seq,
        },
    ).rowcount
    return n == 1


def bulgu_yaz(
    conn: Connection,
    pid: str,
    *,
    system: str,
    channel: str,
    decision: str,
    mode: str,
    severity: str,
    bulgu: str,
    kaynak: str,
    check_id: str | None = None,
    kaynak_hash: str | None = None,
    workflow_id: uuid.UUID | None = None,
    requirement_id: uuid.UUID | None = None,
    korelasyon: Mapping[str, Any] | None = None,
    feed_seq: str | None = None,
) -> bool:
    n = conn.execute(
        text(
            "INSERT INTO guard_bulgu (project_id, check_id, system, channel, decision, mode, "
            "severity, bulgu, kaynak, kaynak_hash, workflow_id, requirement_id, korelasyon, "
            "feed_seq, olusturma) VALUES (:pid, :c, :s, :ch, :d, :m, :sv, :b, :k, :h, :w, :r, "
            "CAST(:kor AS jsonb), :f, clock_timestamp()) ON CONFLICT DO NOTHING"
        ),
        {
            "pid": pid,
            "c": check_id,
            "s": system,
            "ch": channel,
            "d": decision,
            "m": mode,
            "sv": severity,
            "b": bulgu,
            "k": kaynak,
            "h": kaynak_hash,
            "w": workflow_id,
            "r": requirement_id,
            "kor": _j(dict(korelasyon or {})),
            "f": feed_seq,
        },
    ).rowcount
    return n == 1


def acik_yuksek_bulgu(
    conn: Connection,
    pid: str,
    *,
    workflow_id: uuid.UUID | None = None,
    requirement_id: uuid.UUID | None = None,
    sonra: datetime | None = None,
) -> str | None:
    """Dış yazım kapısı (a): bu iş akışında/gereksinimde geçerli istisnası olmayan, yüksek
    ciddiyetli, BAĞLAYICI moddaki (`shadow` değil) `block`/`redact` bulgusu.

    - Gözlem (`mode='shadow'`) bulguları kapıyı kapatmaz (karar: gözlem modu TP'yi asla
      bloklamaz; portalda yalnız bilgi satırı).
    - İstisna `istisna_gecerli` ile aynı kurala bağlıdır: verilmiş, geri alınmamış, süresi
      dolmamış (kod-tur1 Ö3).
    - `sonra` verilirse yalnız o andan SONRA oluşan bulgular sayılır (owner açışı yalnız açılış
      anındaki bulguları kapsar). İki taraf da DB saatidir (`clock_timestamp()`; K10).
    - Dönüş: AP bulgusunda `check_id`, Temel paket (yerel T0) bulgusunda `'T0'`."""
    if workflow_id is None and requirement_id is None:
        return None
    r = conn.execute(
        text(
            "SELECT coalesce(b.check_id, 'T0') FROM guard_bulgu b WHERE b.project_id = :pid "
            "AND b.severity IN ('high', 'critical') AND b.decision IN ('block', 'redact') "
            "AND b.mode <> 'shadow' "
            "AND (CAST(:sonra AS timestamptz) IS NULL "
            "OR b.olusturma > CAST(:sonra AS timestamptz)) "
            "AND ((CAST(:w AS uuid) IS NOT NULL AND b.workflow_id = CAST(:w AS uuid)) OR "
            "(CAST(:r AS uuid) IS NOT NULL AND b.requirement_id = CAST(:r AS uuid))) "
            "AND NOT EXISTS (SELECT 1 FROM guard_istisna i WHERE i.project_id = b.project_id "
            "AND i.check_id = b.check_id AND i.olay = 'granted' "
            "AND (i.son_gecerlilik IS NULL OR i.son_gecerlilik > now()) "
            "AND NOT EXISTS (SELECT 1 FROM guard_istisna x WHERE x.project_id = i.project_id "
            "AND x.exception_id = i.exception_id AND x.olay = 'revoked')) "
            "ORDER BY b.olusturma DESC LIMIT 1"
        ),
        {"pid": pid, "w": workflow_id, "r": requirement_id, "sonra": sonra},
    ).scalar()
    return r


# ------------------------------------------------------------------ outbox


def outbox_ekle(
    conn: Connection,
    pid: str,
    *,
    tur: str,
    kaynak_tablo: str,
    kaynak_id: uuid.UUID,
    system: str,
    channel: str | None = None,
    reason: str = "mirror",
    meta: Mapping[str, Any] | None = None,
) -> uuid.UUID:
    """Referans satırı (içerik yok). Çağıranın işleminde (aynı `conn`) yazılır."""
    row_id = uuid.uuid4()
    conn.execute(
        text(
            "INSERT INTO guard_outbox (id, project_id, tur, kaynak_tablo, kaynak_id, system, "
            "channel, reason, meta, olusturma) VALUES (:id, :pid, :t, :kt, :ki, :s, :c, :r, "
            "CAST(:m AS jsonb), clock_timestamp())"
        ),
        {
            "id": row_id,
            "pid": pid,
            "t": tur,
            "kt": kaynak_tablo,
            "ki": kaynak_id,
            "s": system,
            "c": channel,
            "r": reason,
            "m": _j(dict(meta or {})),
        },
    )
    return row_id


@dataclass(frozen=True)
class OutboxSatiri:
    id: uuid.UUID
    project_id: str
    tur: str
    kaynak_tablo: str
    kaynak_id: uuid.UUID
    system: str
    channel: str | None
    reason: str
    meta: dict[str, Any]
    olusturma: datetime


TARAMA_PENCERESI_GUN: Final = 37  # eskime (7 g) + duraklama payı (30 g); bkz. `bekleyenler`
TUR_SILME: Final = "silme"


def bekleyenler(
    conn: Connection,
    pid: str,
    limit: int = 100,
    *,
    turler: Sequence[str] | None = None,
    haric_turler: Sequence[str] | None = None,
    haric_idler: Sequence[uuid.UUID] = (),
    pencere_gun: int | None = None,
) -> list[OutboxSatiri]:
    """Gönderilmemiş outbox satırları (en eski önce).

    - `turler` / `haric_turler`: tür süzgeci (silme kuyruğu ayrı ve önceliklidir).
    - `haric_idler`: bu turda zaten denenmiş ya da süreç içi geri çekilmedeki satırlar.
    - `pencere_gun`: yalnız son N gün (mimar Ö9: `(project_id, tur, olusturma)` dizini üzerinde
      sınırlı tarama; eskime 7 günden eski silme dışı satırları zaten kapatır)."""
    kosul = ""
    if turler is not None:
        kosul += " AND o.tur = ANY(:turler)"
    if haric_turler:
        kosul += " AND NOT (o.tur = ANY(:haric_turler))"
    if haric_idler:
        kosul += " AND NOT (o.id = ANY(:haric_idler))"
    if pencere_gun is not None:
        kosul += " AND o.olusturma >= now() - make_interval(days => :pg)"
    rows = (
        conn.execute(
            text(
                "SELECT o.id, o.project_id, o.tur, o.kaynak_tablo, o.kaynak_id, o.system, "
                "o.channel, o.reason, o.meta, o.olusturma FROM guard_outbox o "
                f"WHERE o.project_id = :pid{kosul} AND NOT EXISTS (SELECT 1 FROM "
                "guard_gonderildi g WHERE g.outbox_id = o.id) ORDER BY o.olusturma, o.id LIMIT :n"
            ),
            {
                "pid": pid,
                "n": limit,
                "turler": list(turler or []),
                "haric_turler": list(haric_turler or []),
                "haric_idler": list(haric_idler),
                "pg": pencere_gun,
            },
        )
        .mappings()
        .all()
    )
    return [OutboxSatiri(**dict(r)) for r in rows]


def bekleyen_silme(conn: Connection, pid: str) -> tuple[int, datetime | None, int]:
    """(bekleyen silme olayı sayısı, en eskisinin zamanı, AP'nin kalıcı reddettiği silme sayısı)
    — portal/denetim uyarısı için. Reddedilen silme terminaldir ama yükümlülük yerine gelmemiştir
    (KVKK §11.2-12); sayısı ayrıca döner (Ö4)."""
    r = conn.execute(
        text(
            "SELECT count(*) FILTER (WHERE g.id IS NULL), "
            "min(o.olusturma) FILTER (WHERE g.id IS NULL), "
            "count(*) FILTER (WHERE g.sonuc = 'rejected') "
            "FROM guard_outbox o LEFT JOIN guard_gonderildi g ON g.outbox_id = o.id "
            "AND g.project_id = o.project_id "
            "WHERE o.project_id = :pid AND o.tur = 'silme'"
        ),
        {"pid": pid},
    ).first()
    return (int(r[0] or 0), r[1], int(r[2] or 0)) if r else (0, None, 0)


def bekleyen_projeler(conn: Connection) -> list[str]:
    return list(
        conn.execute(
            text(
                "SELECT DISTINCT o.project_id FROM guard_outbox o WHERE (o.tur = 'silme' OR "
                "o.olusturma >= now() - make_interval(days => :pg)) AND NOT EXISTS "
                "(SELECT 1 FROM guard_gonderildi g WHERE g.outbox_id = o.id)"
            ),
            {"pg": TARAMA_PENCERESI_GUN},
        ).scalars()
    )


def gonderildi_yaz(
    conn: Connection, pid: str, sonuclar: Iterable[tuple[uuid.UUID, str, str | None]]
) -> int:
    n = 0
    for outbox_id, sonuc, hata in sonuclar:
        n += conn.execute(
            text(
                "INSERT INTO guard_gonderildi (project_id, outbox_id, sonuc, hata) "
                "VALUES (:pid, :o, :s, :h) ON CONFLICT ON CONSTRAINT guard_gonderildi_outbox_uq "
                "DO NOTHING"
            ),
            {"pid": pid, "o": outbox_id, "s": sonuc, "h": (hata or None) and hata[:500]},
        ).rowcount
    return n


def imlec_oku(conn: Connection, pid: str) -> str | None:
    return conn.execute(
        text(
            "SELECT imlec FROM guard_feed_imlec WHERE project_id = :pid "
            "ORDER BY olusturma DESC, id DESC LIMIT 1"
        ),
        {"pid": pid},
    ).scalar()


def imlec_yaz(conn: Connection, pid: str, imlec: str) -> None:
    conn.execute(
        text(
            "INSERT INTO guard_feed_imlec (project_id, imlec, olusturma) "
            "VALUES (:pid, :i, clock_timestamp())"
        ),
        {"pid": pid, "i": imlec},
    )


def kararlar(
    conn: Connection, pid: str, requirement_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, KararSatiri]:
    """Gereksinim başına son karar (portal rozeti için toplu okuma)."""
    if not requirement_ids:
        return {}
    rows = (
        conn.execute(
            text(
                f"SELECT DISTINCT ON (requirement_id) {_KARAR_KOLON} FROM guard_karar "
                "WHERE project_id = :pid AND requirement_id = ANY(:ids) "
                "ORDER BY requirement_id, olusturma DESC, id"
            ),
            {"pid": pid, "ids": list(requirement_ids)},
        )
        .mappings()
        .all()
    )
    return {r["requirement_id"]: _satir(r) for r in rows}


def pii_desen_yaz(
    conn: Connection,
    pid: str,
    *,
    policy_version: str,
    desenler: Sequence[Mapping[str, str]],
    reddedilen: int,
    ozet: str,
    feed_seq: str,
) -> bool:
    """AP ek PII desen sürümü (0060). Tekil `(project_id, feed_seq)`; tekrar yok sayılır (False)."""
    n = conn.execute(
        text(
            "INSERT INTO guard_pii_desen (project_id, policy_version, desenler, reddedilen, ozet, "
            "feed_seq, olusturma) VALUES (:pid, :pv, CAST(:d AS jsonb), :r, :o, :f, "
            "clock_timestamp()) ON CONFLICT ON CONSTRAINT guard_pii_desen_feed_uq DO NOTHING"
        ),
        {
            "pid": pid,
            "pv": policy_version,
            "d": _j([{"kind": d["kind"], "pattern": d["pattern"]} for d in desenler]),
            "r": reddedilen,
            "o": ozet,
            "f": feed_seq,
        },
    ).rowcount
    return bool(n)


def son_pii_desen(conn: Connection, pid: str) -> list[Any]:
    """Projenin en yüksek sürümlü ek PII desenleri (`[{kind, pattern}]`); kayıt yoksa boş."""
    r = conn.execute(
        text(
            "SELECT desenler FROM guard_pii_desen WHERE project_id = :pid "
            # Sayısal sürüm (p-N) azalan; aynı sürümde sonraki feed olayı kazanır.
            "ORDER BY CASE WHEN policy_version ~ '^p-[0-9]{1,9}$' "
            "THEN CAST(substring(policy_version FROM 3) AS bigint) ELSE -1 END DESC, "
            "feed_seq DESC "
            "LIMIT 1"
        ),
        {"pid": pid},
    ).scalar()
    return list(r) if isinstance(r, list) else []
