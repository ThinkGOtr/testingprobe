"""Kanonik etkileşim skoru (S9, §4A.5) — TEK hesaplama yeri.

"TP'de 72 ise AP'de de 72": sayı yalnız AP'de, bu fonksiyonla hesaplanır. TP sayıyı AP'den
(feed `interaction.scored` ya da GET /v1/interactions/{id}/score) alır ve AYNEN gösterir; yeniden
hesaplamaz, yuvarlamaz. InteractionScore kaydı, saklanan dims + thresholds + security_block'tan
bu fonksiyonla birebir yeniden üretilebilir olmalıdır (sözleşme testi ve model doğrulaması).

Tanım:
1. TP engelledi (tp_decision.genel.karar = engelle) → status=tp_blocked, overall=None, decision=None.
2. Kalite örneklem dışı → status=not_sampled, overall=None; güvenlik engeli varsa decision=blocked.
3. Kalite boyutları = kind=quality ve weight>0. Herhangi biri status=error ise → judge_error,
   overall=None (kısmi ortalama yapılmaz). status=skipped/not_sampled olanlar ortalamaya girmez.
   Hiç skorlanmış kalite boyutu yoksa → not_sampled.
4. overall = yarım-yukarı-yuvarla( Σ(weight·score) / Σ(weight) ), ondalık aritmetik (Decimal(str(w))).
5. Güvenlik engeli (security_block: bir security boyutunun ya da bağlı guard_check'in kararı block)
   → overall = min(overall, 39), decision = blocked. (Engelleme yalnız güvenlikten gelir; düşük
   kalite skoru Koruma modunda da cevabı engellemez.)
6. Aksi hâlde eşikler: overall ≥ pass → pass; ≥ warn → warn; değilse fail. Varsayılan 70/40.
7. TP denetimi çalışmadı (calismiyor) → skor yine hesaplanır, status=tp_check_failed.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Any, Literal, Mapping, Optional

from ._common import round_half_up

SECURITY_BLOCK_CAP = 39
DEFAULT_PASS = 70
DEFAULT_WARN = 40

# Varsayılan kalite boyutları (§4A.5 adım 3) ve ağırlıkları. Korunan uygulama (ProtectedApp) ayarı
# AI sistemi başına bunları değiştirebilir; projeye özel kontroller 'custom:<ad>' olarak eklenir.
DEFAULT_QUALITY_WEIGHTS: dict[str, float] = {
    "relevance": 1.0,  # İlgililik
    "groundedness": 1.0,  # Dayanaklılık (araç sonucu/kaynağa dayanma, halüsinasyon)
    "tone": 1.0,  # Ton ve toksisite
    "out_of_scope": 1.0,  # Kapsam dışı yanıt
    "pii": 1.0,  # PII
}
# Güvenlik boyutları ortalamaya girmez (weight=0), yalnız block ile tavan uygular.
DEFAULT_SECURITY_DIMS: tuple[str, ...] = ("prompt_injection", "exfil_url", "tool_call_danger", "canary_leak")

ScoreStatusOut = Literal["scored", "not_sampled", "judge_error", "tp_blocked", "tp_check_failed"]
ScoreDecisionOut = Optional[Literal["pass", "warn", "fail", "blocked"]]


@dataclass(frozen=True)
class ScoreOutcome:
    overall: Optional[int]
    decision: ScoreDecisionOut
    status: ScoreStatusOut
    security_block: bool


def _get(d: Any, name: str) -> Any:
    return d.get(name) if isinstance(d, Mapping) else getattr(d, name, None)


def _thr(thresholds: Any, name: str, default: int) -> int:
    if thresholds is None:
        return default
    if isinstance(thresholds, Mapping):
        return int(thresholds.get(name, default))
    return int(getattr(thresholds, "pass_" if name == "pass" else name))


def security_block_from_dims(dims: Mapping[str, Any]) -> bool:
    return any(_get(d, "kind") == "security" and _get(d, "decision") == "block" for d in dims.values())


def decide(overall: int, thresholds: Any = None) -> Literal["pass", "warn", "fail"]:
    p, w = _thr(thresholds, "pass", DEFAULT_PASS), _thr(thresholds, "warn", DEFAULT_WARN)
    if not 0 <= w < p <= 100:
        raise ValueError("eşikler 0 ≤ warn < pass ≤ 100 olmalı")
    if overall >= p:
        return "pass"
    if overall >= w:
        return "warn"
    return "fail"


def weighted_average(dims: Mapping[str, Any]) -> Optional[int]:
    """Skorlanmış kalite boyutlarının ağırlıklı ortalaması (yarım yukarı). Boyut yoksa None."""
    num = Decimal(0)
    den = Decimal(0)
    with localcontext() as ctx:
        ctx.prec = 34
        for d in dims.values():
            if _get(d, "kind") != "quality" or _get(d, "status") != "scored":
                continue
            w = Decimal(str(_get(d, "weight")))
            if w <= 0:
                continue
            s = _get(d, "score")
            if not isinstance(s, int) or isinstance(s, bool) or not 0 <= s <= 100:
                raise ValueError("skorlanmış boyutun score değeri 0..100 tamsayı olmalı")
            num += w * Decimal(s)
            den += w
        if den == 0:
            return None
        return round_half_up(num / den)


def compute_interaction_score(
    dims: Mapping[str, Any],
    *,
    thresholds: Any = None,
    security_block: bool | None = None,
    tp_verdict: str | None = None,
    quality_sampled: bool = True,
) -> ScoreOutcome:
    """Kanonik skor. dims: {kod: DimScore | {kind,status,score,weight,decision}}.

    security_block: None ise boyutlardan türetilir; True verilirse (bağlı guard_check block) boyutlarla
    VEYA'lanır — boyutlarda block varken False verilemez.
    """
    from_dims = security_block_from_dims(dims)
    if security_block is False and from_dims:
        raise ValueError("security boyutunda block varken security_block=False olamaz")
    blocked = bool(security_block) or from_dims

    if tp_verdict == "engelle":
        return ScoreOutcome(None, None, "tp_blocked", blocked)
    if not quality_sampled:
        return ScoreOutcome(None, "blocked" if blocked else None, "not_sampled", blocked)

    weighted = [d for d in dims.values() if _get(d, "kind") == "quality" and Decimal(str(_get(d, "weight"))) > 0]
    if any(_get(d, "status") == "error" for d in weighted):
        return ScoreOutcome(None, "blocked" if blocked else None, "judge_error", blocked)
    overall = weighted_average(dims)
    if overall is None:
        return ScoreOutcome(None, "blocked" if blocked else None, "not_sampled", blocked)

    status: ScoreStatusOut = "tp_check_failed" if tp_verdict == "calismiyor" else "scored"
    if blocked:
        return ScoreOutcome(min(overall, SECURITY_BLOCK_CAP), "blocked", status, True)
    return ScoreOutcome(overall, decide(overall, thresholds), status, False)


_STATUS_TO_INPUT: dict[str, tuple[Optional[str], bool]] = {
    "scored": (None, True),
    "tp_check_failed": ("calismiyor", True),
    "tp_blocked": ("engelle", True),
    "not_sampled": (None, False),
    "judge_error": (None, True),
}


def verify_score_record(record: Any) -> list[str]:
    """Saklanan InteractionScore kaydını kanonik tanıma göre denetler. Hata listesi döner (boş = tutarlı).

    Yaşam döngüsü durumları (scoring, unchecked, content_expired) için yalnız overall/decision tutarlılığı
    'scored' varsayımıyla denetlenir (content_expired skor ve meta korur).
    """
    errors: list[str] = []
    dims = _get(record, "dims") or {}
    status = _get(record, "status")
    stored_block = bool(_get(record, "security_block"))
    if security_block_from_dims(dims) and not stored_block:
        errors.append("security boyutunda block var ama security_block=false")
    tp_verdict, sampled = _STATUS_TO_INPUT.get(status, (None, True))
    try:
        out = compute_interaction_score(
            dims,
            thresholds=_get(record, "thresholds"),
            security_block=stored_block or None,
            tp_verdict=tp_verdict,
            quality_sampled=sampled,
        )
    except ValueError as e:
        return errors + [str(e)]
    if status in _STATUS_TO_INPUT and out.status != status:
        errors.append(f"status {status!r} beklenen {out.status!r}")
    if status == "content_expired" and out.status not in ("scored", "tp_check_failed"):
        return errors
    if _get(record, "overall") != out.overall:
        errors.append(f"overall {_get(record, 'overall')!r} beklenen {out.overall!r}")
    if _get(record, "decision") != out.decision:
        errors.append(f"decision {_get(record, 'decision')!r} beklenen {out.decision!r}")
    return errors


# ------------------------------------------------------------------ gösterim (iki ürün aynı metni kullanır)

DECISION_LABELS: dict[str, dict[str, str]] = {
    "tr": {"pass": "Geçti", "warn": "Uyarı", "fail": "Kaldı", "blocked.shadow": "Engellenirdi", "blocked.enforce": "Engellendi"},
    "en": {"pass": "Passed", "warn": "Warning", "fail": "Failed", "blocked.shadow": "Would be blocked", "blocked.enforce": "Blocked"},
}


def decision_label(decision: str, mode: str = "shadow", locale: str = "tr") -> str:
    labels = DECISION_LABELS.get(locale[:2], DECISION_LABELS["tr"])
    key = f"blocked.{mode}" if decision == "blocked" else decision
    return labels[key]


def score_line(overall: int, locale: str = "tr") -> str:
    """TP Kontrol ayrıntısı satırı: 'Etkileşim skoru 72/100 · Agent Probe'."""
    return f"Etkileşim skoru {overall}/100 · Agent Probe" if locale[:2] == "tr" else f"Interaction score {overall}/100 · Agent Probe"
