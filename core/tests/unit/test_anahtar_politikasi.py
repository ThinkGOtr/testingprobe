"""scripts/anahtar-politikasi.sh — security-check 6'nın anahtar değişkeni politikası.

Dar istisna: bayi asistanının DEMOAPP_ASISTAN_API_KEY'i yalnızca demo-app-api'de bulunabilir;
ANTHROPIC_* ve GITHUB_ACTIONS_READ_TOKEN kuralı (yalnızca core-worker) aynen kalır.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
POLITIKA = REPO / "scripts" / "anahtar-politikasi.sh"
SECURITY_CHECK = REPO / "scripts" / "security-check.sh"

SERVISLER = (
    "core-api",
    "core-worker",
    "review-portal",
    "jira-sim",
    "toolchain-worker",
    "test-runner",
    "playwright-mcp",
    "app-mcp",
    "demo-app-api",
    "demo-app-web",
    "postgres",
    "edge",
)

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash yok")


def _bash(betik: str, girdi: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", f'set -euo pipefail; . "{POLITIKA}"; {betik}'],
        input=girdi,
        capture_output=True,
        text=True,
        check=False,
    )


def _izinli(servis: str, degisken: str) -> bool:
    return _bash(f'anahtar_izinli "{servis}" "{degisken}"').returncode == 0


@pytest.mark.parametrize("servis", SERVISLER)
def test_asistan_anahtari_yalniz_demo_app_api(servis: str) -> None:
    assert _izinli(servis, "DEMOAPP_ASISTAN_API_KEY") is (servis == "demo-app-api")


@pytest.mark.parametrize("servis", SERVISLER)
@pytest.mark.parametrize(
    "degisken", ["ANTHROPIC_API_KEY", "ANTHROPIC_WORKSPACE_ID", "GITHUB_ACTIONS_READ_TOKEN"]
)
def test_anthropic_kurali_aynen_yalniz_core_worker(servis: str, degisken: str) -> None:
    # İstisna ANTHROPIC_* adlarını genişletmez: demo-app-api'de de yasaktır.
    assert _izinli(servis, degisken) is (servis == "core-worker")


def test_politika_disi_degisken_bu_denetimin_konusu_degil() -> None:
    assert _izinli("demo-app-web", "DEMOAPP_TEST_TOKEN")


SAHTE = """
servis_degiskeni_var() {
  case " $TASIYANLAR " in *" $1 "*) [ "$2" = DEMOAPP_ASISTAN_API_KEY ] ;; *) return 1 ;; esac
}
"""


def _ihlaller(tasiyanlar: list[str], servisler: list[str]) -> list[str]:
    sonuc = _bash(
        f'TASIYANLAR="{" ".join(tasiyanlar)}"; {SAHTE}\nasistan_anahtari_ihlalleri',
        girdi="\n".join(servisler) + "\n",
    )
    assert sonuc.returncode == 0, sonuc.stderr
    return sonuc.stdout.split()


def test_ihlal_yok_yalniz_demo_app_api_tasirsa() -> None:
    assert _ihlaller(["demo-app-api"], list(SERVISLER)) == []


def test_baska_servis_tasirsa_ihlal_core_worker_dahil() -> None:
    assert _ihlaller(
        ["demo-app-api", "core-worker", "demo-app-web", "test-runner"], list(SERVISLER)
    ) == ["core-worker", "test-runner", "demo-app-web"]


def test_calismayan_servis_sorulmaz() -> None:
    assert _ihlaller(["core-worker"], ["demo-app-api", "core-api"]) == []


def test_calisan_servisler_ps_satirlarindan() -> None:
    satirlar = "\n".join(
        [
            "core-worker\trunning\thealthy\t0\t-\ttp-core-worker-1",
            "demo-app-api\trunning\thealthy\t0\t-\ttp-demo-app-api-1",
            "migrate\texited\t-\t0\t-\ttp-migrate-1",
        ]
    )
    sonuc = _bash('calisan_servisler "$(cat)"', girdi=satirlar)
    assert sonuc.stdout.split() == ["core-worker", "demo-app-api"]


def test_security_check_istisnayi_kullanir_ve_anthropic_listesi_aynen() -> None:
    metin = SECURITY_CHECK.read_text(encoding="utf-8")
    assert '. "$(dirname "$0")/anahtar-politikasi.sh"' in metin
    assert 'calisan_servisler "$rows" | asistan_anahtari_ihlalleri' in metin
    assert (
        "for var in ANTHROPIC_API_KEY ANTHROPIC_WORKSPACE_ID GITHUB_ACTIONS_READ_TOKEN; do" in metin
    )
    assert (
        "for svc in core-api review-portal jira-sim toolchain-worker test-runner playwright-mcp "
        "app-mcp demo-app-api demo-app-web; do"
    ) in metin
    sonuc = subprocess.run(["bash", "-n", str(SECURITY_CHECK)], capture_output=True, text=True)
    assert sonuc.returncode == 0, sonuc.stderr
