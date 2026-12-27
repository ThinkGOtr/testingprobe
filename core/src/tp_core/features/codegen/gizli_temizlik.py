"""B15 veri temizliği: eski eşleme kayıtlarındaki düz gizli test verisi değerini atfa çevirir.

E2E 2026-12-24 B15: `script_codegen.eslesme` adım argümanlarında gizli işaretli test verisinin
(`ortak.demo_parola`) değeri düz duruyordu (eskiler dahil). Yeni kayıtlar atıflı yazılır
(`service._atifli`, geçitte `ai_call`); bu modül mevcut kayıtları aynı kuralla düzeltir:

- Alanlar: `script_codegen.eslesme`, `script_codegen.ilk_eslesme`, `script_codegen.dogrulama`,
  `step_mapping.argumanlar`, `step_mapping.kanit_ref`.
- Dönüşüm `render.atifli_esleme` (yalnız serbest metin alanları; değer → `{veri:<anahtar>}`,
  atfa dönemeyen kalan geçiş `•••`; kısa sır kelime sınırlı). Gizli değerler proje bağlamında
  çözülür (`testveri.gizli_eslemi`, `gizli_degerler`: ortam/proje sırları + sabit demo parolası
  takması) — bu yüzden alembic migrasyonu değil, proje başına koşturulan bir komuttur.
- Gizli kayıt sayısı çözülebilen değer sayısından büyükse (sırrı ortamda tanımsız kayıt) özet
  `uyari` taşır: o kayıtların değeri bilinmediği için aranamaz.
- `ai_call` (`--ai-call`): `maskeli_girdi` / `cikti` / `hata` içinde gizli değer geçen satırlar
  YALNIZ SAYILIR. Tablo append-only'dir (uygulama rolü UPDATE yetkisizdir) ve her satır denetim
  zincirinde `satir_sha256` ile çapalıdır: yeniden yazmak çapayı bozar. Temizlik sahip kararı +
  yetkili rol ister; bu komut yazmaz.
- **İdempotent:** atıflı kayıt yeniden yazılmaz; ikinci `--apply` 0 değişiklik yapar.
- **Geri alınamaz** (değer bilerek silinir); üretilen kod etkilenmez (değeri ortamdan okur).
  `--apply` değer içermeyen özetle `codegen.gizli_temizlik` denetim olayı yazar.

CLI: ``python -m tp_core.features.codegen.gizli_temizlik --pid <pid> [--apply] [--ai-call]``
(varsayılan dry-run; çıktı JSON özet, değer içermez).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

ALANLAR = ("eslesme", "ilk_eslesme", "dogrulama")
AI_CALL_ALANLARI = ("maskeli_girdi", "cikti", "hata")


@dataclass
class TemizlikOzeti:
    pid: str
    gizli_kayit_sayisi: int = 0
    gizli_deger_sayisi: int = 0
    script_codegen: dict[str, int] = field(default_factory=dict)  # alan → değişecek satır
    step_mapping: int = 0
    ai_call: int | None = None  # gizli değer geçen satır (yalnız sayım; None: taranmadı)
    uyari: list[str] = field(default_factory=list)
    uygulandi: bool = False

    def ozet(self) -> dict[str, Any]:
        return asdict(self)


def _donustur(obj: Any, eslem: dict[str, str], gizliler: list[str]) -> Any:
    from tp_core.features.codegen.render import atifli_esleme

    return atifli_esleme(obj, eslem, gizliler)


def _like(deger: str) -> str:
    return "%" + deger.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def ai_call_sayimi(session: Session, gizliler: list[str]) -> int:
    """Bağlamdaki projede gizli değer (düz ya da JSON kaçışlı) geçen `ai_call` satırı sayısı."""
    from tp_core.proje import mevcut_pid

    desenler = sorted({_like(v) for g in gizliler for v in (g, json.dumps(g)[1:-1]) if v})
    if not desenler:
        return 0
    kosul = " OR ".join(
        f"COALESCE({alan}::text, '') LIKE :d{i}"
        for i in range(len(desenler))
        for alan in AI_CALL_ALANLARI
    )
    parametreler: dict[str, Any] = {f"d{i}": d for i, d in enumerate(desenler)}
    parametreler["pid"] = mevcut_pid()
    return int(
        session.execute(
            text(f"SELECT count(*) FROM ai_call WHERE project_id = :pid AND ({kosul})"),
            parametreler,
        ).scalar_one()
    )


def temizle(
    session: Session, pid: str, *, uygula: bool = False, ai_call: bool = False
) -> TemizlikOzeti:
    """Bağlamdaki projenin kayıtlarını tarar; `uygula` ise atıflı biçimi yazar (ai_call hariç)."""
    from tp_core.audit import audit_on_commit
    from tp_core.features.testveri import service as testveri
    from tp_core.models import StepMapping
    from tp_core.models.codegen_feature import ScriptCodegen

    eslem = testveri.gizli_eslemi(session)
    gizliler = testveri.gizli_degerler(session)
    kayitlar = testveri.gizli_anahtarlar(session)
    cozulen = set(eslem.values()) & kayitlar
    ozet = TemizlikOzeti(
        pid=pid, gizli_kayit_sayisi=len(kayitlar), gizli_deger_sayisi=len(gizliler)
    )
    if len(kayitlar) > len(cozulen):
        ozet.uyari.append(
            f"{len(kayitlar) - len(cozulen)} gizli test verisi kaydının değeri çözülemedi "
            "(sır ortamda/projede tanımsız ya da değeri belirsiz): o değerler aranmadı"
        )
    if not gizliler:
        return ozet
    if ai_call:
        ozet.ai_call = ai_call_sayimi(session, gizliler)
        if ozet.ai_call:
            ozet.uyari.append(
                "ai_call satırları append-only ve denetim zincirinde çapalı: bu komut yazmaz "
                "(sahip kararı + yetkili rol gerekir)"
            )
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
        eski_args = list(m.argumanlar or [])
        args = _donustur({"args": eski_args}, eslem, gizliler)["args"]
        kanit = (
            _donustur({"evidence_ref": m.kanit_ref}, eslem, gizliler)["evidence_ref"]
            if m.kanit_ref
            else m.kanit_ref
        )
        if args != eski_args or kanit != m.kanit_ref:
            ozet.step_mapping += 1
            if uygula:
                m.argumanlar = args
                m.kanit_ref = kanit
    ozet.uygulandi = uygula
    if uygula:
        audit_on_commit(
            session,
            "system",
            "codegen.gizli_temizlik",
            f"proje:{pid}",
            {
                "script_codegen": dict(ozet.script_codegen),
                "step_mapping": ozet.step_mapping,
                "ai_call_sayim": ozet.ai_call,
            },
        )
    return ozet


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI kabuğu
    ap = argparse.ArgumentParser(
        description="Eşleme kayıtlarındaki gizli test verisini atfa çevirir (varsayılan dry-run)"
    )
    ap.add_argument("--pid", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--ai-call", action="store_true", help="ai_call satırlarını say (yazmaz)")
    ns = ap.parse_args(argv)
    from tp_core.models import session_scope
    from tp_core.proje import proje_icinde

    with proje_icinde(ns.pid, kaynak="cli"), session_scope() as s:
        sonuc = temizle(s, ns.pid, uygula=ns.apply, ai_call=ns.ai_call).ozet()
    json.dump(sonuc, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
