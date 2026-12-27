"""Xray Cloud test yönetimi adaptörü (``TestManagementPort``).

Akış: ``POST /api/v2/authenticate`` (client id/secret → bearer token) → ``POST
/api/v2/import/test/bulk`` (adımlarla Manual Test) → ``GET .../{jobId}/status`` ile iş bitene
kadar bekleme → Jira REST ile story bağlantısı. Idempotency Jira'daki ``tp-<uuid>`` etiketiyle.
Yerelde aynı API'yi ``jira-sim`` (``/xray/api/v2``) sunar.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx

from tp_core.integrations.jira import (
    JiraSettings,
    JiraUnavailable,
    Sleep,
    get_jira_settings,
    send_with_retry,
)
from tp_core.integrations.testmgmt import (
    CaseContent,
    TestManagementError,
    case_description_text,
    case_labels,
    find_by_label,
    link_to_story,
    wiki_escape,
    wiki_noformat,
)
from tp_core.ports import JiraPort, PublishedCase

TERMINAL = {"successful", "failed", "partially_successful", "unsuccessful"}


class XrayError(TestManagementError):
    pass


# B16: kimlik doğrulama hatası sınıfları → kullanıcıya tek, anlaşılır mesaj (yayın önizlemesi,
# yayın sonucu, Ayarlar bağlantı testi aynı metni gösterir).
KIMLIK_HATA_MESAJLARI: dict[str, str] = {
    "lisans": (
        'Xray lisansı geçersiz ya da süresi dolmuş (Xray: "Invalid app license"). Yayın '
        "yapılamaz — Jira yöneticinize başvurun (Xray uygulama lisansı yenilenmeli)."
    ),
    "kimlik": (
        "Xray kimlik doğrulaması başarısız: API anahtarı (client id/secret) reddedildi. Jira "
        "yöneticinize başvurun; Xray API anahtarı yenilenmeli."
    ),
    "erisim": "Xray'e ulaşılamadı (ağ ya da Xray sunucu hatası). Biraz sonra yeniden deneyin.",
    "yapilandirma": (
        "Xray API anahtarı tanımlı değil (XRAY_CLIENT_ID / XRAY_CLIENT_SECRET). Yöneticinize "
        "başvurun."
    ),
}


class XrayAuthError(XrayError):
    """Xray kimlik doğrulaması başarısız. `sinif`: `lisans` | `kimlik` | `erisim` |
    `yapilandirma` (``KIMLIK_HATA_MESAJLARI``). Bütün yayın işini etkiler: case başına ayrı
    denenmez (B16)."""

    def __init__(self, message: str, sinif: str) -> None:
        super().__init__(message)
        self.sinif = sinif if sinif in KIMLIK_HATA_MESAJLARI else "kimlik"

    @property
    def kullanici_mesaji(self) -> str:
        return KIMLIK_HATA_MESAJLARI[self.sinif]


def kimlik_hatasi_sinifi(status: int, metin: str) -> str:
    """`/authenticate` HTTP yanıtı → hata sınıfı (lisans | kimlik | erisim)."""
    if status >= 500 or status == 429:
        return "erisim"
    if "license" in metin.lower() or "lisans" in metin.lower():
        return "lisans"
    return "kimlik"


class XrayClient:
    def __init__(
        self,
        base_url: str,
        client_id: str,
        client_secret: str,
        *,
        http: httpx.Client | None = None,
        timeout_s: float = 30.0,
        max_retries: int = 3,
        backoff_s: float = 0.5,
        sleep: Sleep = time.sleep,
        poll_interval_s: float = 1.0,
        poll_timeout_s: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._http = http or httpx.Client()
        self._timeout = httpx.Timeout(timeout_s, connect=min(timeout_s, 5.0))
        self._max_retries = max_retries
        self._backoff_s = backoff_s
        self._sleep = sleep
        self._poll_interval_s = poll_interval_s
        self._poll_timeout_s = poll_timeout_s
        self._token: str | None = None

    def _send(
        self,
        method: str,
        path: str,
        *,
        auth: bool = True,
        json: Any = None,
        idempotent: bool | None = None,
    ) -> Any:
        what = f"Xray {method} {path}"
        for attempt in range(2):  # süresi dolmuş token için bir kez yeniden kimlik doğrula
            headers = {"Accept": "application/json"}
            if auth:
                headers["Authorization"] = f"Bearer {self.authenticate(force=attempt > 0)}"
            resp = send_with_retry(
                self._http,
                method,
                f"{self.base_url}/api/v2{path}",
                what=what,
                max_retries=self._max_retries,
                backoff_s=self._backoff_s,
                sleep=self._sleep,
                timeout=self._timeout,
                headers=headers,
                json=json,
                idempotent=idempotent,
            )
            if resp.status_code == 401 and auth and attempt == 0:
                continue
            if resp.status_code >= 400:
                metin = _error_text(resp)
                mesaj = f"{what} → HTTP {resp.status_code}: {metin}"
                if not auth and path == "/authenticate":
                    raise XrayAuthError(mesaj, kimlik_hatasi_sinifi(resp.status_code, metin))
                raise XrayError(mesaj)
            try:
                return resp.json()
            except ValueError as exc:
                raise XrayError(f"{what}: JSON olmayan yanıt") from exc
        raise XrayError(f"{what}: kimlik doğrulama başarısız")  # pragma: no cover

    def authenticate(self, force: bool = False) -> str:
        if self._token and not force:
            return self._token
        try:
            token = self._send(
                "POST",
                "/authenticate",
                auth=False,
                json={"client_id": self._client_id, "client_secret": self._client_secret},
                idempotent=True,  # token almak yan etkisizdir; 5xx'te güvenle tekrarlanır
            )
        except JiraUnavailable as exc:
            raise XrayAuthError(f"Xray POST /authenticate: {exc}", "erisim") from exc
        if not isinstance(token, str) or not token:
            raise XrayAuthError("Xray kimlik doğrulaması token döndürmedi", "kimlik")
        self._token = token
        return token

    def import_tests(self, tests: list[dict[str, Any]]) -> dict[str, Any]:
        """Toplu içe aktarımı başlatır ve iş bitene kadar bekler; ``result`` sözlüğünü döner."""
        job = self._send("POST", "/import/test/bulk", json=tests)
        job_id = job.get("jobId") if isinstance(job, dict) else None
        if not job_id:
            raise XrayError(f"Xray içe aktarımı iş kimliği döndürmedi: {job!r}")
        deadline = time.monotonic() + self._poll_timeout_s
        waited = 0.0
        while True:
            status = self._send("GET", f"/import/test/bulk/{job_id}/status")
            state = str(status.get("status") or "")
            if state in TERMINAL:
                result = status.get("result") or {}
                result["status"] = state
                return result
            if time.monotonic() > deadline or waited > self._poll_timeout_s:
                raise XrayError(f"Xray içe aktarımı zaman aşımı (iş {job_id}, durum {state})")
            self._sleep(self._poll_interval_s)
            waited += self._poll_interval_s


def _error_text(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:300]
    if isinstance(body, dict):
        return str(body.get("error") or body.get("errorMessages") or body)
    return str(body)


def _step_data(case: CaseContent, data: str | None) -> str:
    """Xray adım verisi (wiki biçimli alan): saldırı verisi ``{noformat}`` içinde, düz değer;
    diğer veri wiki karakterleri kaçışlanarak."""
    if data and any(d.is_attack_payload and d.value == data for d in case.test_data):
        return wiki_noformat(data)
    return wiki_escape(data)


class XrayTestManagement:
    """Onaylı case'i Xray Cloud Manual Test'i olarak yayınlar (adımlar Xray adım alanında).

    Şema v3 bilgileri (teknik, öncelik + gerekçe, doğrulama noktası, test verisi, temizlik…)
    açıklama metninde ve etiketlerde taşınır (``case_labels``). Jira ``priority`` alanına yazılmaz:
    öncelik şeması proje yapılandırmasına bağlıdır.
    """

    name = "xray"

    def __init__(self, xray: XrayClient, jira: JiraPort, project: str) -> None:
        self.xray = xray
        self.jira = jira
        self.project = project

    def check_connection(self) -> None:
        """Bağlantı ön kontrolü (B16): yeni token ister; başarısızsa ``XrayAuthError``. Yazma
        yapmaz; token önbelleğe alınır (ardından gelen yayın aynı token'ı kullanır)."""
        self.xray.authenticate(force=True)

    def find_existing(self, case_id: UUID) -> str | None:
        return find_by_label(self.jira, self.project, case_id)

    def _payload(self, case: CaseContent, story_key: str) -> dict[str, Any]:
        return {
            "testtype": "Manual",
            "fields": {
                "project": {"key": self.project},
                "summary": case.title[:255],
                "description": case_description_text(case, story_key, steps_table=False, wiki=True),
                "labels": case_labels(case),
            },
            "steps": [
                {
                    "action": wiki_escape(s.action),
                    "data": _step_data(case, s.data),
                    "result": wiki_escape(s.expected),
                }
                for s in case.steps
            ],
        }

    def publish_case(self, case: Mapping[str, Any], story_key: str) -> PublishedCase:
        content = CaseContent.from_mapping(case)
        key = self.find_existing(content.case_id)
        if key is None:
            result = self.xray.import_tests([self._payload(content, story_key)])
            issues = result.get("issues") or []
            if result.get("status") != "successful" or not issues:
                raise XrayError(f"Xray içe aktarımı başarısız: {result.get('errors') or result}")
            key = str(issues[0]["key"])
        link_to_story(self.jira, key, story_key, None)
        url = getattr(self.jira, "issue_url", None)
        return PublishedCase(
            case_id=content.case_id, external_key=key, url=url(key) if url else None
        )


def get_xray_client(
    settings: JiraSettings | None = None, *, http: httpx.Client | None = None
) -> XrayClient:
    s = settings or get_jira_settings()
    cid = s.xray_client_id.get_secret_value() if s.xray_client_id else ""
    secret = s.xray_client_secret.get_secret_value() if s.xray_client_secret else ""
    if not (cid and secret):
        if not s.is_simulator:
            raise XrayAuthError("XRAY_CLIENT_ID/XRAY_CLIENT_SECRET tanımlı değil", "yapilandirma")
        cid, secret = "sim", "sim"
    return XrayClient(s.xray_base_url, cid, secret, http=http)
