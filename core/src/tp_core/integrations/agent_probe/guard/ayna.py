"""Asenkron içerik aynası: kaynağında tam hâli tutulmayan içeriği outbox ile AP'ye gönderir.

Kullanım (kod-tur2 TP Ö9, mimar Y-Ö3):
- gözlemde asistan/ajan araç sonucunun TAM gövdesi (`tool_call.sonuc_ozeti` 500 karakterle
  kırpılır; AP'nin geri kalanı görmesi gerekir),
- gözlemde codegen çıktısı ve gereksinim girdisi (AP senkron beklenmez; gözlem TP'yi bloklamaz).

Outbox tasarımı korunur: `guard_outbox` yine yalnız **referans** tutar (`kaynak_tablo=
'guard_icerik'`). İçerik `guard_icerik`'e **yazım anında maskeli** (sınırlı sır temizliği + her
zaman açık PII maskesi; `GuardClient` oturumu) ve ≤32 KB segmentlere bölünmüş, toplam ≤224 KB
(AP istek yumuşak sınırı) olarak yazılır. Gönderim anında `GuardClient.prepare_event` yine çalışır
(yer tutucular olduğu gibi kalır). Satır gönderim sonucu yazılınca ya da `SAKLAMA_GUN` sonra
`guard.mirror` turunda silinir (`temizle`).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.integrations.agent_probe.guard import depo

SEGMENT_TAVANI: Final = 32 * 1024
METIN_TAVANI: Final = 224 * 1024
SAKLAMA_GUN: Final = 8  # outbox eskimesi (7 g) + 1 g pay


def _maskele(pid: str, metin: str) -> str:
    from tp_core.integrations.agent_probe.guard.hazirla import (
        GuardClient,
        _bilinen_sirlar,
        sinirli_sir_temizligi,
    )

    temiz, _ = sinirli_sir_temizligi(metin, _bilinen_sirlar())
    maskeli, _ = GuardClient()._oturum(pid).mask_text(temiz)
    return maskeli


def bol(segment_id: str, metin: str, kaynak: str) -> list[dict[str, str]]:
    """≤`SEGMENT_TAVANI` parçalar (`id#i`); tek parçada id aynen kalır."""
    if len(metin) <= SEGMENT_TAVANI:
        return [{"id": segment_id, "text": metin, "source": kaynak}]
    return [
        {
            "id": f"{segment_id}#{i // SEGMENT_TAVANI}",
            "text": metin[i : i + SEGMENT_TAVANI],
            "source": kaynak,
        }
        for i in range(0, len(metin), SEGMENT_TAVANI)
    ]


def icerik_aynasi(
    conn: Connection,
    pid: str,
    *,
    system: str,
    channel: str,
    segmentler: Sequence[tuple[str, str, str]],
    reason: str = "mirror",
    meta: Mapping[str, Any] | None = None,
    korelasyon: Mapping[str, Any] | None = None,
) -> uuid.UUID | None:
    """`(segment_id, metin, kaynak)` listesini maskeleyip `guard_icerik`'e, referansını outbox'a
    yazar (çağıranın işleminde). Boş içerikte None. Toplam metin `METIN_TAVANI` ile kırpılır."""
    kalan = METIN_TAVANI
    out: list[dict[str, str]] = []
    for sid, metin, kaynak in segmentler:
        if kalan <= 0:
            break
        if not (metin or "").strip():
            continue
        parca = _maskele(pid, metin[:kalan])
        kalan -= len(parca)
        out += bol(sid, parca, kaynak)
    if not out:
        return None
    icerik_id = uuid.uuid4()
    conn.execute(
        text(
            "INSERT INTO guard_icerik (id, project_id, segmentler, korelasyon, olusturma) "
            "VALUES (:id, :pid, CAST(:s AS jsonb), CAST(:k AS jsonb), clock_timestamp())"
        ),
        {
            "id": icerik_id,
            "pid": pid,
            "s": json.dumps(out, ensure_ascii=False),
            "k": json.dumps(dict(korelasyon or {}), ensure_ascii=False, default=str),
        },
    )
    depo.outbox_ekle(
        conn,
        pid,
        tur="guard_event",
        kaynak_tablo="guard_icerik",
        kaynak_id=icerik_id,
        system=system,
        channel=channel,
        reason=reason,
        meta={k: v for k, v in dict(meta or {}).items() if k in ("workflow_id", "karar", "kaynak")},
    )
    return icerik_id


def oku(
    conn: Connection, pid: str, icerik_id: uuid.UUID
) -> tuple[list[Any], dict[str, Any]] | None:
    r = conn.execute(
        text("SELECT segmentler, korelasyon FROM guard_icerik WHERE id = :i AND project_id = :pid"),
        {"i": icerik_id, "pid": pid},
    ).first()
    if r is None:
        return None
    return list(r[0] or []), dict(r[1] or {})


def temizle(conn: Connection, pid: str) -> int:
    """Gönderim sonucu yazılmış (accepted/rejected/expired/skipped) ya da `SAKLAMA_GUN`'den eski
    ayna içeriğini siler."""
    return int(
        conn.execute(
            text(
                "DELETE FROM guard_icerik i WHERE i.project_id = :pid AND ("
                "i.olusturma < now() - make_interval(days => :g) OR EXISTS (SELECT 1 FROM "
                "guard_outbox o JOIN guard_gonderildi g ON g.outbox_id = o.id AND "
                "g.project_id = o.project_id WHERE o.project_id = :pid "
                "AND o.kaynak_tablo = 'guard_icerik' AND o.kaynak_id = i.id))"
            ),
            {"pid": pid, "g": SAKLAMA_GUN},
        ).rowcount
        or 0
    )
