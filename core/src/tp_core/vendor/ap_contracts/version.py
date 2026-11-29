"""Dağıtım düzeyinde agent sürümü ve soru kimliği (§4A.5).

- Sürüm = dağıtım. TP için parmak izi: tp_fingerprint(build etiketi, rules/assistant/** ağaç hash'i,
  ürün bilgi paketi MANIFEST.commit, assistant ve assistant_deep model kimlikleri).
- Tur başına değişenler (rol, kaynak, derin, model) sürüm DEĞİLDİR; etkileşimin öznitelikleridir.
- TP ayar değişikliği yeni sürüm üretmez ("Yapılandırma değişti" olayı ayrı yazılır).
- Dış ajanlarda X-Agent-Version başlığı ya da Home AI sistemi kaydındaki elle girilen sürüm → external_fingerprint.
- question_key = HMAC(tenant_key, normalize(maskeli soru) ‖ rota_kalibi?) — AP hesaplar.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

TP_FINGERPRINT_TAG = "tp-dv1"
EXTERNAL_FINGERPRINT_TAG = "ext-dv1"
QUESTION_KEY_TAG = "qk1"


def canonical_json(obj: Any) -> bytes:
    """Kanonik JSON: sıralı anahtar, boşluksuz ayraç, UTF-8 (ASCII kaçışı yok)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha256_tag(payload: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(payload)).hexdigest()


def _req(name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} boş olamaz")
    return value.strip()


def tp_fingerprint(
    build_label: str,
    rules_hash: str,
    manifest_commit: str,
    assistant_model: str,
    assistant_deep_model: str,
) -> str:
    """TP Asistanı dağıtım parmak izi. Girdilerden herhangi biri değişirse yeni sürüm."""
    return _sha256_tag(
        [
            TP_FINGERPRINT_TAG,
            _req("build_label", build_label),
            _req("rules_hash", rules_hash),
            _req("manifest_commit", manifest_commit),
            _req("assistant_model", assistant_model),
            _req("assistant_deep_model", assistant_deep_model),
        ]
    )


def external_fingerprint(ai_system_id: str, version_label: str) -> str:
    """Dış ajan / uygulama içi AI özelliği için sürüm parmak izi (X-Agent-Version ya da elle girilen sürüm)."""
    return _sha256_tag([EXTERNAL_FINGERPRINT_TAG, _req("ai_system_id", ai_system_id), _req("version_label", version_label)])


_SKIP_PARTS = {"__pycache__"}


def tree_hash(root: str | Path, files: Iterable[Path] | None = None) -> str:
    """Bir dizin ağacının deterministik hash'i (rules/assistant/** paket hash'i için).

    Kural: gizli (nokta ile başlayan) yollar ve __pycache__ atlanır; sembolik bağlar reddedilir;
    her dosya için '<posix göreli yol>\\0<sha256(içerik)>\\n' satırları yol sırasıyla birleştirilip hash'lenir.
    """
    base = Path(root)
    if not base.is_dir():
        raise ValueError(f"dizin değil: {base}")
    candidates = sorted(files) if files is not None else sorted(p for p in base.rglob("*"))
    h = hashlib.sha256()
    count = 0
    for p in candidates:
        rel = p.relative_to(base)
        if any(part.startswith(".") or part in _SKIP_PARTS for part in rel.parts):
            continue
        if p.is_symlink():
            raise ValueError(f"sembolik bağ desteklenmez: {rel.as_posix()}")
        if not p.is_file():
            continue
        h.update(rel.as_posix().encode("utf-8") + b"\0" + hashlib.sha256(p.read_bytes()).hexdigest().encode() + b"\n")
        count += 1
    if count == 0:
        raise ValueError(f"boş ağaç: {base}")
    return "sha256:" + h.hexdigest()


# ------------------------------------------------------------------ soru kimliği

_PLACEHOLDER = re.compile(r"<<([A-Z][A-Z0-9]*(?:_[A-Z][A-Z0-9]*)*)(?:_[0-9]+)?>>")
_WS = re.compile(r"\s+")
_TRAILING = re.compile(r"[\s?!.…]+$")


def _tr_lower(text: str) -> str:
    # Türkçe büyük/küçük harf: İ→i, I→ı; Python lower() tek başına kullanılmaz.
    return text.replace("İ", "i").replace("I", "ı").lower()


def normalize_question(masked: str) -> str:
    """Maskeli soruyu karşılaştırma için normalize eder.

    NFKC → maske yer tutucuları türüne indirgenir (<<PII_EMAIL_1>> → <<PII_EMAIL>>) ve korunur →
    geri kalan metin Türkçe küçük harfe → boşluk sıkıştırma → sondaki ?!. atılır.
    """
    text = unicodedata.normalize("NFKC", masked)
    out: list[str] = []
    pos = 0
    for m in _PLACEHOLDER.finditer(text):
        out.append(_tr_lower(text[pos : m.start()]))
        out.append(f"<<{m.group(1)}>>")
        pos = m.end()
    out.append(_tr_lower(text[pos:]))
    joined = _WS.sub(" ", "".join(out)).strip()
    return _TRAILING.sub("", joined)


def question_key(tenant_key: bytes, masked_question: str, rota_kalibi: str | None = None) -> str:
    """qk1:<hex> — kiracı anahtarlı HMAC-SHA256. tenant_key ≥32 bayt (KMS'teki kiracı içerik anahtarı ailesinden)."""
    if not isinstance(tenant_key, (bytes, bytearray)) or len(tenant_key) < 32:
        raise ValueError("tenant_key en az 32 bayt olmalı")
    msg = canonical_json([QUESTION_KEY_TAG, normalize_question(masked_question), rota_kalibi or ""])
    return f"{QUESTION_KEY_TAG}:" + hmac.new(bytes(tenant_key), msg, hashlib.sha256).hexdigest()
