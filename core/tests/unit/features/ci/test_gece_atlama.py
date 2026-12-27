"""Gece koşusu atlamaları (B19 görünürlük, B21) ve depo bağlı olmayan projede yoklama (B8).

- B19: geç kalan gece işi (`gec_kaldi`) yalnız log değil, denetim kaydı da bırakır.
- B21: GitHub kipinde `GITHUB_REPO`'su olmayan projede gece koşusu açılmaz ("atlandı: repo
  yok"); her gece kırmızı (`error`) koşu üretiyordu. Ertesi günün zinciri yine planlanır.
- B8 kalıntısı: depo bağlı olmayan koşunun `ci.github_poll` işi 5 denemede `failed` olmaz;
  koşu bir kez açık nedenle kapanır, iş başarıyla biter.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from tests.unit.conftest import *  # noqa: F403
from tests.unit.features.ci.helpers import artefakt_kok  # noqa: F401
from tp_core.features.ci import service, services
from tp_core.models import Run

# 2026-11-02 02:00 TR = 2026-11-01 23:00 UTC
PLAN = datetime(2026, 11, 1, 23, 0, tzinfo=UTC)
TARIH = "2026-11-02"


@pytest.fixture
def repo_yok(proje, artefakt_kok: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: F811
    """GitHub kipi, projede `GITHUB_REPO` yok, sahte forge/GitHub istemcisi yok (canlı B21)."""
    monkeypatch.delenv("GITHUB_REPO", raising=False)
    monkeypatch.delenv("TP_CI_NIGHTLY_SAAT", raising=False)
    with services.override(mode=lambda: "github", artifacts_root=lambda: artefakt_kok):
        yield


def _kosu_sayisi(engine) -> int:
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(Run))


def _gece_isleri(engine) -> list[str]:
    with engine.connect() as c:
        return list(
            c.execute(
                text("SELECT idempotency_key FROM job WHERE tur = 'ci.nightly' ORDER BY 1")
            ).scalars()
        )


def test_repo_bagli_degilse(repo_yok) -> None:
    assert services.repo_bagli() is False
    assert services.repo_bagli("org/mobil-depo") is True  # ayrı platform deposu kendi deposuyla


def test_repo_yoksa_gece_kosusu_acilmaz_zincir_surer(engine, repo_yok) -> None:
    with services.override(now=lambda: PLAN + timedelta(seconds=5)):
        sonuc = service.nightly_job(engine, TARIH)
    assert sonuc == {"run_id": None, "yeni": False, "atlandi": "repo_yok"}
    assert _kosu_sayisi(engine) == 0  # kırmızı koşu yok
    assert _gece_isleri(engine) == ["ci.nightly:2026-11-03"]  # depo bağlanınca ertesi gece koşar


def test_repo_yoksa_yoklama_failed_olmaz_kosu_bir_kez_kapanir(engine, repo_yok) -> None:
    with Session(engine, expire_on_commit=False) as s, s.begin():
        rid = service._enqueue(s, None, "manual", isteyen="sunucu", dispatch=True)["run_id"]
    assert service.github_poll(engine, rid, 0) == {"durum": "atlandi", "neden": "repo_yok"}
    with Session(engine) as s:
        run = s.get(Run, rid)
        assert run.sonuc == "error"
        assert run.artefaktlar["hata"] == service.REPO_YOK_HATA
    # Bitmiş koşuda ikinci tur sessizce atlanır (yeniden deneme hatası yok).
    assert service.github_poll(engine, rid, 1)["durum"] == "atlandi"


def test_github_kipi_repo_dolu_override_yok_gece_kosusu_acilir(
    engine, repo_yok, proje_ayar
) -> None:
    """Gerçek kontrol (sahte forge/GitHub istemcisi yok): `GITHUB_REPO` dolu → koşu açılır."""
    proje_ayar(GITHUB_REPO="org/demo")
    assert "forge" not in services._overrides and "github" not in services._overrides
    assert services.repo_bagli() is True
    with services.override(now=lambda: PLAN + timedelta(seconds=5)):
        sonuc = service.nightly_job(engine, TARIH)
    assert sonuc["yeni"] is True and sonuc["run_id"]
    with Session(engine) as s:
        run = s.get(Run, sonuc["run_id"])
        assert (run.kaynak, run.tetik) == ("github", "nightly")


def test_repo_yoksa_gec_kalan_iste_denetim_gurultusu_yok(engine, repo_yok) -> None:
    """Depo kontrolü gecikme kontrolünden önce: deposuz projede her gece kayıt üretilmez."""
    with services.override(now=lambda: PLAN + timedelta(hours=13)):
        assert service.nightly_job(engine, TARIH)["atlandi"] == "repo_yok"
    with engine.connect() as c:
        n = c.execute(
            text("SELECT count(*) FROM audit_event WHERE eylem = 'ci.nightly_skipped'")
        ).scalar_one()
    assert n == 0


def test_gec_kalan_gece_isi_denetim_kaydi_birakir(
    engine, repo_yok, proje_ayar, caplog: pytest.LogCaptureFixture
) -> None:
    proje_ayar(GITHUB_REPO="org/demo")
    with services.override(now=lambda: PLAN + timedelta(hours=13, minutes=47)):
        sonuc = service.nightly_job(engine, TARIH)
    assert sonuc["atlandi"] == "gec_kaldi"
    assert sonuc["gecikme_s"] == 13 * 3600 + 47 * 60
    assert "827 dk geç" in caplog.text
    with engine.connect() as c:
        kayit = c.execute(
            text("SELECT aktor, nesne, ozet FROM audit_event WHERE eylem = 'ci.nightly_skipped'")
        ).one()
    assert kayit.aktor == "system:gece" and kayit.nesne == f"nightly:{TARIH}"
    assert kayit.ozet["neden"] == "gec_kaldi" and kayit.ozet["gecikme_s"] == 49620
    assert _kosu_sayisi(engine) == 0
