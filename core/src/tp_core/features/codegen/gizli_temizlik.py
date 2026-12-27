"""B15 veri temizliği: eski eşleme kayıtlarındaki düz gizli test verisi değerini atfa çevirir.

E2E 2026-12-24 B15: `script_codegen.eslesme` adım argümanlarında gizli işaretli test verisinin
(`ortak.demo_parola`) değeri düz duruyordu (eskiler dahil). Yeni kayıtlar atıflı yazılır
(`service._atifli`); bu modül mevcut kayıtları aynı kuralla düzeltir:

- Alanlar: `script_codegen.eslesme`, `script_codegen.ilk_eslesme`, `script_codegen.dogrulama`,
  `step_mapping.argumanlar`, `step_mapping.kanit_ref`.
- Dönüşüm `render.atifli_esleme` (değer → `{veri:<anahtar>}`, atfa dönemeyen kalan geçiş `•••`;
  yapısal alanlar değişmez). Gizli değerler proje bağlamında çözülür (`testveri.gizli_eslemi`,
  `gizli_degerler`: ortam/proje sırları + sabit demo parolası takması) — bu yüzden alembic
  migrasyonu değil, proje başına koşturulan bir komuttur.
- **İdempotent:** atıflı kayıt yeniden yazılmaz; ikinci `--apply` 0 değişiklik yapar.
- **Geri alınamaz** (değer bilerek silinir); üretilen kod etkilenmez (değeri ortamdan okur),
  eşleme kaydı yalnız gösterim ve iz içindir.

CLI: ``python -m tp_core.features.codegen.gizli_temizlik --pid <pid> [--apply]``
(varsayılan dry-run; çıktı JSON özet, değer içermez).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

ALANLAR = ("eslesme", "ilk_eslesme", "dogrulama")


@dataclass
class TemizlikOzeti:
    pid: str
    gizli_deger_sayisi: int = 0
    script_codegen: dict[str, int] = field(default_factory=dict)  # alan → değişecek satır
    step_mapping: int = 0
    uygulandi: bool = False

    def ozet(self) -> dict[str, Any]:
        return asdict(self)


def _donustur(obj: Any, eslem: dict[str, str], gizliler: list[str]) -> Any:
    from tp_core.features.codegen.render import atifli_esleme

    return atifli_esleme({"_": obj}, eslem, gizliler)["_"]


def temizle(session: Session, pid: str, *, uygula: bool = False) -> TemizlikOzeti:
    """Bağlamdaki projenin kayıtlarını tarar; `uygula` ise atıflı biçimi yazar."""
    from tp_core.features.testveri import service as testveri
    from tp_core.models import StepMapping
    from tp_core.models.codegen_feature import ScriptCodegen

    eslem = testveri.gizli_eslemi(session)
    gizliler = testveri.gizli_degerler(session)
    ozet = TemizlikOzeti(pid=pid, gizli_deger_sayisi=len(gizliler))
    if not gizliler:
        return ozet
    for cg in session.scalars(select(ScriptCodegen)):
        for alan in ALANLAR:
            eski = getattr(cg, alan)
            if eski is None:
                continue
            yeni = _donustur(eski, eslem, gizliler)
            if yeni != eski:
                ozet.script_codegen[alan] = ozet.script_codegen.get(alan, 0) + 1
                if uygula:
                    setattr(cg, alan, yeni)
    for m in session.scalars(select(StepMapping)):
        args = _donustur(list(m.argumanlar or []), eslem, gizliler)
        kanit = _donustur(m.kanit_ref, eslem, gizliler) if m.kanit_ref else m.kanit_ref
        if args != list(m.argumanlar or []) or kanit != m.kanit_ref:
            ozet.step_mapping += 1
            if uygula:
                m.argumanlar = args
                m.kanit_ref = kanit
    ozet.uygulandi = uygula
    return ozet


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI kabuğu
    ap = argparse.ArgumentParser(
        description="Eşleme kayıtlarındaki gizli test verisini atfa çevirir (varsayılan dry-run)"
    )
    ap.add_argument("--pid", required=True)
    ap.add_argument("--apply", action="store_true")
    ns = ap.parse_args(argv)
    from tp_core.models import session_scope
    from tp_core.proje import proje_icinde

    with proje_icinde(ns.pid, kaynak="cli"), session_scope() as s:
        sonuc = temizle(s, ns.pid, uygula=ns.apply).ozet()
    json.dump(sonuc, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
