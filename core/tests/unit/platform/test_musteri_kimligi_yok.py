"""KR-7 / GV-08 (e2e 2026-12-26 tur 1): PUBLIC repoda müşteri kimliği (org/proje/AI sistemi) yok.

Yasak kimlikler burada da açık yazılmaz: dosyalardaki her 12 haneli onaltılık belirteç SHA-256
özetiyle karşılaştırılır. Örneklerde yer tutucu kullanılır (`0123456789ab`, `abcdef012345`,
`h-000000000000`).

Not (MG-K8): özetler GİZLİLİK SAĞLAMAZ; 12 haneli onaltılık uzay (2^48) kaba kuvvetle taranabilir.
Amaç kimliği sır olarak saklamak değil (kimlikler sır değil), düz metin tekrarını engellemektir."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[4]
YASAK_OZETLER = frozenset(
    {
        "8a3269634dcfb74a2a12d43b6abcbdac5159c424e6014a6b5928f20f26723f80",
        "ac04ae96535f74b867e13028cab3ab9c2923808d4338bc33979bfc7f9460edef",
        "67d1f90890992591c8932f932fb9424d22828ad65d500e1190508648c2db92ec",
    }
)
_BELIRTEC = re.compile(rb"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])")


def _dosyalar() -> list[Path]:
    try:
        cikti = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard"],
            cwd=KOK,
            capture_output=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git deposu değil")
    return [KOK / p for p in cikti.decode().splitlines() if p]


def test_repoda_musteri_kimligi_yok() -> None:
    bulunan: list[str] = []
    for yol in _dosyalar():
        try:
            veri = yol.read_bytes()
        except OSError:
            continue
        if b"\0" in veri[:4096]:
            continue
        for m in _BELIRTEC.finditer(veri):
            if hashlib.sha256(m.group(0)).hexdigest() in YASAK_OZETLER:
                bulunan.append(str(yol.relative_to(KOK)))
                break
    assert bulunan == [], f"müşteri kimliği içeren dosyalar: {bulunan}"
