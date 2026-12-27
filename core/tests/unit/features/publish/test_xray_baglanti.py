"""B16: Xray kimlik doğrulama hatası (lisans / kimlik / erişim) — önizlemede ön kontrol, yayında
tek toplu hata, Ayarlar'daki bağlantı testi. Xray sahtedir (httpx.MockTransport); ağ yok."""

# ruff: noqa: F811  (paylaşılan fikstürler parametre adıyla kullanılır)
from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select

from tests.unit.features.cases.helpers import run_jobs
from tests.unit.features.publish.test_publish import (  # noqa: F401  (fikstürler)
    _ctx,
    hazir,
    xray_ortami,
    yayin_analist,
    yayin_testci,
)
from tp_core.features.publish import service as publish
from tp_core.integrations.jira import JiraSettings, RestJira
from tp_core.integrations.xray import (
    KIMLIK_HATA_MESAJLARI,
    XrayAuthError,
    XrayClient,
    XrayTestManagement,
    get_xray_client,
)
from tp_core.models import AuditEvent, ExternalRef, session_scope

LISANS = {"error": "Authentication failed. Invalid app license!"}


class SahteXray:
    """Xray Cloud sahte uçları: `/authenticate` yanıtı ayarlanır, istekler kaydedilir."""

    def __init__(self, status: int = 403, govde: Any = None) -> None:
        self.status = status
        self.govde = LISANS if govde is None else govde
        self.istekler: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.istekler.append(request.url.path)
        if request.url.path.endswith("/authenticate"):
            return httpx.Response(self.status, json=self.govde)
        return httpx.Response(500, json={"error": "beklenmeyen çağrı"})

    def istemci(self) -> XrayClient:
        return XrayClient(
            "https://xray.test",
            "id",
            "secret",
            http=httpx.Client(transport=httpx.MockTransport(self)),
            sleep=lambda _: None,
        )


@pytest.mark.parametrize(
    ("status", "govde", "sinif"),
    [
        (403, LISANS, "lisans"),
        (401, {"error": "Authentication failed. Invalid client credentials!"}, "kimlik"),
        (503, {"error": "down"}, "erisim"),
    ],
)
def test_kimlik_hatasi_siniflari(status: int, govde: Any, sinif: str) -> None:
    sahte = SahteXray(status, govde)
    with pytest.raises(XrayAuthError) as e:
        sahte.istemci().authenticate()
    assert e.value.sinif == sinif
    assert e.value.kullanici_mesaji == KIMLIK_HATA_MESAJLARI[sinif]


def test_ag_hatasi_erisim_sinifi() -> None:
    def kopuk(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("bağlantı yok", request=request)

    c = XrayClient(
        "https://xray.test",
        "id",
        "s",
        http=httpx.Client(transport=httpx.MockTransport(kopuk)),
        sleep=lambda _: None,
        max_retries=0,
    )
    with pytest.raises(XrayAuthError) as e:
        c.authenticate()
    assert e.value.sinif == "erisim"


def test_anahtar_tanimsiz_yapilandirma_sinifi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("XRAY_CLIENT_ID", "")
    monkeypatch.setenv("XRAY_CLIENT_SECRET", "")
    with pytest.raises(XrayAuthError) as e:
        get_xray_client(JiraSettings())
    assert e.value.sinif == "yapilandirma"


def test_lisans_gecersizken_yayin_tek_toplu_hata_ve_hicbir_case_denenmez(
    engine: Engine,
    jira: RestJira,
    xray_ortami,
    hazir,
) -> None:
    """Önceden: her case için ayrı `Xray POST /authenticate → HTTP 403` satırı. Şimdi ön kontrol
    başarısız → `toplu_hata` (sınıf: lisans), sonuç satırı yok, intent/ExternalRef yazılmaz."""
    _, _, a, _ = hazir
    sahte = SahteXray()
    tm = XrayTestManagement(sahte.istemci(), jira, "TPD")
    publish.set_targets_factory(lambda: publish.Targets(tm, jira))
    try:
        sonuc = publish.run_publish(_ctx([a["id"], a["id"]]), engine)
    finally:
        publish.set_targets_factory(None)
    assert sonuc["sonuclar"] == []
    assert sonuc["toplu_hata"] == {
        "tur": "xray_kimlik",
        "sinif": "lisans",
        "mesaj": KIMLIK_HATA_MESAJLARI["lisans"],
    }
    assert all(p.endswith("/authenticate") for p in sahte.istekler)
    with session_scope() as s:
        assert s.scalars(select(ExternalRef)).all() == []
        eylemler = s.scalars(select(AuditEvent.eylem)).all()
    assert "publish.blocked" in eylemler and "publish.failed" not in eylemler


def test_is_sirasinda_kimlik_hatasi_kalan_caseleri_denemez(
    engine: Engine,
    jira: RestJira,
    xray_ortami,
    hazir,
) -> None:
    """Ön kontrol geçti ama yayın sırasında token yenilenemedi: kalan case denenmez, tek hata."""
    _, _, a, _ = hazir
    denenen: list[str] = []

    class Tm:
        name = "xray"

        def check_connection(self) -> None:
            return None

        def find_existing(self, case_id: uuid.UUID) -> None:
            return None

        def publish_case(self, case: Any, story_key: str) -> Any:
            denenen.append(story_key)
            raise XrayAuthError(
                "Xray POST /authenticate → HTTP 403: Invalid app license!", "lisans"
            )

    publish.set_targets_factory(lambda: publish.Targets(Tm(), jira))  # type: ignore[arg-type]
    try:
        sonuc = publish.run_publish(_ctx([a["id"], a["id"]]), engine)
    finally:
        publish.set_targets_factory(None)
    assert len(denenen) == 1, sonuc
    assert sonuc["sonuclar"] == [] and sonuc["toplu_hata"]["sinif"] == "lisans"


def test_baglanti_kontrolu_isi_onizleme_ve_onbellek(
    api: TestClient,
    engine: Engine,
    jira: RestJira,
    xray_ortami,
    hazir,
) -> None:
    rid, _, _, _ = hazir
    on = api.get("/publish/preview", params={"requirement_id": str(rid)}).json()
    assert on["hedef"] == "xray" and on["baglanti"] is None  # kontrol yok → portal ister
    assert api.get("/publish/xray-baglanti").json()["baglanti"] is None

    sahte = SahteXray()
    tm = XrayTestManagement(sahte.istemci(), jira, "TPD")
    publish.set_targets_factory(lambda: publish.Targets(tm, jira))
    try:
        from tp_core.workflow.service import Principal

        with session_scope() as s:
            publish.request_xray_baglanti(s, Principal("testci", ("tester",), "portal"))
        run_jobs(engine)
    finally:
        publish.set_targets_factory(None)

    on = api.get("/publish/preview", params={"requirement_id": str(rid)}).json()
    b = on["baglanti"]
    assert b["ok"] is False and b["sinif"] == "lisans"
    assert b["mesaj"] == KIMLIK_HATA_MESAJLARI["lisans"] and b["zaman"]
    # Taze sonuç: POST (yenile yok) işi yeniden açmaz, önbellekten döner.
    r = api.post("/publish/xray-baglanti")
    assert r.status_code == 200 and r.json()["baglanti"]["sinif"] == "lisans"
    assert sahte.istekler == ["/api/v2/authenticate"]


def test_jira_hedefinde_baglanti_kontrolu_yok(api: TestClient, hazir) -> None:
    rid, _, _, _ = hazir
    assert (
        api.get("/publish/preview", params={"requirement_id": str(rid)}).json()["baglanti"] is None
    )
    r = api.post("/publish/xray-baglanti")
    assert r.status_code == 200 and r.json() == {"hedef": "jira", "durum": "done", "baglanti": None}


def test_mcp_yayin_sonucu_toplu_hatayi_tek_mesajla_hata_sayar() -> None:
    from tp_core.mcp_server.server import _publish_failed

    sonuc: dict[str, Any] = {
        "sonuclar": [],
        "toplu_hata": {"tur": "xray_kimlik", "sinif": "lisans", "mesaj": "Lisans geçersiz."},
    }
    assert _publish_failed(sonuc) is True
    assert sonuc["mesaj"] == "Yayın yapılamadı: Lisans geçersiz."
