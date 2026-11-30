"""`urun_kodu → ai_system_id` göçü (v4.1 §5.4d, §8.3a; alembic 0054 alanları).

Eski ajan testi kayıtları (`ajan_urunu_baglantisi`, `ajan_testi_talebi`; alembic 0039/0041) statik
`rules/agent-probe/urunler.yaml` ürün kodunu taşır. Hedef, Home `project.ai_systems[].id`'dir.

- **Eşleme kaynağı:** `ai_sistemi_eslemesi` (proje başına `urun_kodu → ai_system_id`; tam DML,
  düzeltilebilir). Tabloda olmayan kod için projenin AI sistemlerinde (`kurulum().ai_systems`)
  aynı kimlik varsa **öneri** yapılır; öneri yalnız `--apply` ile eşleme tablosuna yazılır.
- **Geri alınabilir:** `urun_kodu` hiç değişmez; `geri_al` yalnız `ai_system_id`'yi NULL yapar.
- **İdempotent:** zaten doğru dolu satır yeniden yazılmaz; ikinci `apply` 0 değişiklik yapar.
- Okuma tarafı (`service.ai_system_id`): kolon → eşleme → `urun_kodu`.

CLI: ``python -m tp_core.features.agent_probe.goc --pid <pid> [--apply | --geri-al]``
(varsayılan dry-run; çıktı JSON özet, değer içermez).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any, Final

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

TABLOLAR: Final = ("ajan_urunu_baglantisi", "ajan_testi_talebi")
OLUSTURAN_ONERI: Final = "goc:oneri"


@dataclass
class GocPlani:
    pid: str
    eslemeler: dict[str, str] = field(default_factory=dict)  # tablodan
    oneriler: dict[str, str] = field(default_factory=dict)  # AI sistemlerinden (yazılmamış)
    eslesmeyen: list[str] = field(default_factory=list)  # karşılığı olmayan urun_kodu
    guncellenecek: dict[str, int] = field(default_factory=dict)  # tablo → satır sayısı
    uygulandi: bool = False

    def ozet(self) -> dict[str, Any]:
        return asdict(self)


def _baglanti(session_or_conn: Session | Connection) -> Connection:
    return session_or_conn.connection() if isinstance(session_or_conn, Session) else session_or_conn


def eslemeler(conn: Connection, pid: str) -> dict[str, str]:
    rows = conn.execute(
        text("SELECT urun_kodu, ai_system_id FROM ai_sistemi_eslemesi WHERE project_id = :pid"),
        {"pid": pid},
    ).all()
    return {r.urun_kodu: r.ai_system_id for r in rows}


def eslenen(session: Session, urun_kodu: str) -> str | None:
    """Bağlamdaki projenin eşleme tablosundaki karşılık (yoksa None)."""
    from tp_core.proje import mevcut_pid

    return eslemeler(session.connection(), mevcut_pid()).get(urun_kodu)


def _kodlar(conn: Connection, pid: str) -> list[str]:
    kodlar: set[str] = set()
    for t in TABLOLAR:
        kodlar |= set(
            conn.execute(
                text(f"SELECT DISTINCT urun_kodu FROM {t} WHERE project_id = :pid"), {"pid": pid}
            ).scalars()
        )
    return sorted(kodlar)


def planla(
    session_or_conn: Session | Connection, pid: str, ai_sistemleri: Iterable[str] | None = None
) -> GocPlani:
    """Dry-run: ne yazılacağını hesaplar (yazmaz)."""
    conn = _baglanti(session_or_conn)
    if ai_sistemleri is None:
        from tp_core.integrations.agent_probe.ap_kurulum import kurulum

        ai_sistemleri = [s.id for s in kurulum(pid).ai_systems]
    sistemler = set(ai_sistemleri)
    plan = GocPlani(pid=pid, eslemeler=eslemeler(conn, pid))
    for kod in _kodlar(conn, pid):
        if kod in plan.eslemeler:
            continue
        if kod in sistemler:
            plan.oneriler[kod] = kod
        else:
            plan.eslesmeyen.append(kod)
    hedef = {**plan.oneriler, **plan.eslemeler}
    for t in TABLOLAR:
        n = 0
        for kod, sid in hedef.items():
            n += conn.execute(
                text(
                    f"SELECT count(*) FROM {t} WHERE project_id = :pid AND urun_kodu = :k "
                    "AND ai_system_id IS DISTINCT FROM :s"
                ),
                {"pid": pid, "k": kod, "s": sid},
            ).scalar_one()
        plan.guncellenecek[t] = n
    return plan


def uygula(
    session_or_conn: Session | Connection,
    pid: str,
    ai_sistemleri: Iterable[str] | None = None,
    *,
    olusturan: str = OLUSTURAN_ONERI,
) -> GocPlani:
    """Önerileri eşleme tablosuna yazar ve `ai_system_id` kolonlarını doldurur (idempotent)."""
    conn = _baglanti(session_or_conn)
    plan = planla(conn, pid, ai_sistemleri)
    for kod, sid in plan.oneriler.items():
        conn.execute(
            text(
                "INSERT INTO ai_sistemi_eslemesi (project_id, urun_kodu, ai_system_id, olusturan) "
                "VALUES (:pid, :k, :s, :o) ON CONFLICT ON CONSTRAINT ai_sistemi_eslemesi_uq "
                "DO NOTHING"
            ),
            {"pid": pid, "k": kod, "s": sid, "o": olusturan},
        )
    for kod, sid in {**plan.oneriler, **plan.eslemeler}.items():
        for t in TABLOLAR:
            conn.execute(
                text(
                    f"UPDATE {t} SET ai_system_id = :s WHERE project_id = :pid "
                    "AND urun_kodu = :k AND ai_system_id IS DISTINCT FROM :s"
                ),
                {"pid": pid, "k": kod, "s": sid},
            )
    plan.uygulandi = True
    return plan


def geri_al(session_or_conn: Session | Connection, pid: str) -> dict[str, int]:
    """`ai_system_id`'yi NULL'a çeker (urun_kodu ve eşleme tablosu korunur)."""
    conn = _baglanti(session_or_conn)
    return {
        t: conn.execute(
            text(
                f"UPDATE {t} SET ai_system_id = NULL WHERE project_id = :pid "
                "AND ai_system_id IS NOT NULL"
            ),
            {"pid": pid},
        ).rowcount
        for t in TABLOLAR
    }


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI kabuğu
    ap = argparse.ArgumentParser(description="urun_kodu → ai_system_id göçü (varsayılan dry-run)")
    ap.add_argument("--pid", required=True)
    grup = ap.add_mutually_exclusive_group()
    grup.add_argument("--apply", action="store_true")
    grup.add_argument("--geri-al", action="store_true")
    ns = ap.parse_args(argv)
    from tp_core.db import get_engine
    from tp_core.proje import proje_icinde

    with proje_icinde(ns.pid, kaynak="cli"), get_engine().begin() as conn:
        if ns.geri_al:
            sonuc: Any = {"geri_alinan": geri_al(conn, ns.pid)}
        elif ns.apply:
            sonuc = uygula(conn, ns.pid).ozet()
        else:
            sonuc = planla(conn, ns.pid).ozet()
    json.dump(sonuc, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
