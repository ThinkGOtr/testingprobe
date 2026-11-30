"""TP Asistanı dağıtım sürümü (v4.1 §4A.5 "Agent sürümü", §8.3a).

Sürüm = dağıtım: `tp_fingerprint(build etiketi, tree_hash(rules/assistant), ürün bilgi paketi
MANIFEST.commit, assistant modeli, assistant_deep modeli)` (`vendor.ap_contracts.version`; AP ile
aynı hesap). Tur başına değişenler (rol, kaynak, derin, model) sürüm DEĞİLDİR; etkileşimin
öznitelikleridir. TP ayar değişikliği yeni sürüm üretmez.

- Build etiketi: imaja build argümanıyla basılan `TP_BUILD_LABEL` (yoksa `dev`).
- MANIFEST.commit: projenin `asistan_durum.paket_commit`'i (worker kalp atışı yazar); yoksa
  `paket-yok`.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from sqlalchemy import Connection, text

from tp_core.proje import pid_param
from tp_core.vendor.ap_contracts.evaluation import DeploymentVersion
from tp_core.vendor.ap_contracts.version import tp_fingerprint, tree_hash

ORTAM_ETIKET: Final = "TP_BUILD_LABEL"
VARSAYILAN_ETIKET: Final = "dev"
PAKET_YOK: Final = "paket-yok"
_ETIKET: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")


def build_etiketi() -> str:
    deger = (os.environ.get(ORTAM_ETIKET) or "").strip()
    return deger if _ETIKET.match(deger) else VARSAYILAN_ETIKET


@lru_cache(maxsize=4)
def _kural_hashi(yol: str, _imza: tuple[int, int]) -> str:
    return tree_hash(yol)


def kural_hashi(rules_dir: Path | None = None) -> str:
    from tp_core.gateway.config import find_rules_dir

    kok = find_rules_dir(rules_dir) / "assistant"
    # Önbellek anahtarı dizinin değişiklik imzası (dosya sayısı + en son mtime): kural paketi
    # değişince yeniden hesaplanır.
    dosyalar = [p for p in kok.rglob("*") if p.is_file()]
    imza = (len(dosyalar), max((p.stat().st_mtime_ns for p in dosyalar), default=0))
    return _kural_hashi(str(kok), imza)


def _modeller(rules_dir: Path | None) -> tuple[str, str]:
    from tp_core.gateway.config import find_rules_dir, load_model_table

    tablo = load_model_table(find_rules_dir(rules_dir))
    return tablo.purpose("assistant").model, tablo.purpose("assistant_deep").model


def paket_commit(conn: Connection | None) -> str:
    if conn is None:
        return PAKET_YOK
    try:
        deger = conn.execute(
            text("SELECT paket_commit FROM asistan_durum WHERE project_id = :pid"), pid_param()
        ).scalar()
    except Exception:
        return PAKET_YOK
    return str(deger).strip() if deger and str(deger).strip() else PAKET_YOK


def dagitim_surumu(
    conn: Connection | None = None, *, rules_dir: Path | None = None
) -> DeploymentVersion:
    asistan, derin = _modeller(rules_dir)
    etiket = build_etiketi()
    return DeploymentVersion(
        label=etiket,
        fingerprint=tp_fingerprint(
            etiket, kural_hashi(rules_dir), paket_commit(conn), asistan, derin
        ),
        source="tp_build",
    )


def surum_ozeti(conn: Connection | None = None, *, rules_dir: Path | None = None) -> dict[str, Any]:
    """`GET /api/surum` gövdesi (sır yok)."""
    dv = dagitim_surumu(conn, rules_dir=rules_dir)
    asistan, derin = _modeller(rules_dir)
    return {
        "label": dv.label,
        "fingerprint": dv.fingerprint,
        "rules_hash": kural_hashi(rules_dir),
        "manifest_commit": paket_commit(conn),
        "assistant_model": asistan,
        "assistant_deep_model": derin,
    }
