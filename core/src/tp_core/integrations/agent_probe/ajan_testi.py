"""TP gereksinimi → AP ajan testi (v4.1 §5.4d; `ap-eval-v1` `/v1/agent-tests`).

Kaynak seçimi (proje bazında, çağrı anında; `kaynak()`):

| Koşul | Kaynak |
|---|---|
| `TP_AGENT_PROBE=sim` (geliştirici kipi) | `sim` |
| geçit `replay` kipinde (REPLAY provaları) | `sim` |
| AP projede kurulu ve onaylı (`kurulum().ap_kurulu`) | `ap` |
| `TP_DEMO_MODE` açık (demo kurulumu) | `sim` |
| diğer (üretim, AP yok) | `yok` — "Agent Probe ile genişletilebilir" (L5); sim ÇALIŞMAZ |

Sözleşme eşlemesi (Şerit C notu): `talep_no` ↔ `ticket_id`, `urun_kodu` ↔ `ai_system_id`,
`requirement_id` ↔ `requirement_ref` (`{key: Jira anahtarı, id: gereksinim uuid}`). Ürün listesi
Home `project.ai_systems[]`'tendir (`kurulum().ai_systems`; TP Asistanı kaydı hariç); statik
`rules/agent-probe/urunler.yaml` yalnız `sim` kaynağında kullanılır.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any, Final, Literal
from uuid import UUID

from tp_core.integrations.agent_probe.ap_kurulum import TP_ASSISTANT_ID, ApKurulum, kurulum
from tp_core.ports import AgentProduct, AgentTestTicket

Kaynak = Literal["ap", "sim", "yok"]

GENISLETILEBILIR_METNI: Final = "Agent Probe ile genişletilebilir"
# AP bileti: APT-<ULID>; sim bileti: APT-<yıl>-<n> (geriye uyum: eski talepler sim'de sorgulanır).
_AP_BILETI: Final = re.compile(r"^APT-[0-9A-HJKMNP-TV-Z]{26}$")
_JIRA_ANAHTARI: Final = re.compile(r"^[A-Z][A-Z0-9_]{0,31}-[0-9]{1,9}$")
_YEREL: Final = re.compile(r"^[a-z]{2}(-[A-Z]{2})?$")
_ACIK: Final = frozenset({"1", "true", "on", "yes", "evet", "acik"})


class AjanTestiKullanilamaz(RuntimeError):
    """Ajan testi kaynağı yok (AP kurulu değil) ya da istek sözleşmeye uymuyor."""


def _demo() -> bool:
    return (os.environ.get("TP_DEMO_MODE") or "").strip().lower() in _ACIK


def kaynak(pid: str | None = None, *, ap: ApKurulum | None = None) -> Kaynak:
    if (os.environ.get("TP_AGENT_PROBE") or "").strip().lower() == "sim":
        return "sim"
    from tp_core.integrations.agent_probe.guard.kip import model_kipi

    if model_kipi() == "replay":
        return "sim"
    if (ap or kurulum(pid)).ap_kurulu:
        return "ap"
    if _demo():
        return "sim"
    return "yok"


def ap_bileti_mi(talep_no: str) -> bool:
    return bool(_AP_BILETI.fullmatch(talep_no or ""))


def urunler(ap: ApKurulum) -> list[AgentProduct]:
    """AP kaynağında ürünler = Home AI sistemleri (TP Asistanı kendi kendini test etmez)."""
    return [
        AgentProduct(kod=s.id, ad=s.ad, aciklama=s.aciklama, hazir=s.hazir)
        for s in ap.ai_systems
        if s.id != TP_ASSISTANT_ID
    ]


SONUCSUZ: Final = "inconclusive"
GEREKSINIM_YOK: Final = "requirement_unavailable"
HATA_METINLERI: Final = {
    SONUCSUZ: (
        "Sonuçsuz: Agent Probe senaryoların yeterli bölümünü değerlendiremedi (geçme oranı yok). "
        "Bu bir başarısızlık değildir; ajan erişilebilir olduğunda testi yeniden başlatın."
    ),
    GEREKSINIM_YOK: (
        "Agent Probe gereksinim metnine ulaşamadı: bu Jira anahtarı için Agent Probe'da önce case "
        "denetimi çalıştırılmalı. Case'leri denetime gönderip testi yeniden başlatın."
    ),
}


def _sonuc(ham: Any) -> dict[str, Any]:
    """AP `AgentTestResult` → TP talep sonucu (portal `toplam/gecen/kalan` alanlarını okur).

    `error=inconclusive` (pass_rate null) "kaldı" DEĞİLDİR: `sonucsuz=True` ayrı durum olarak
    gösterilir; sayılar türetilmez (AP-S)."""
    if ham is None:
        return {}
    d = ham.model_dump(exclude_none=True)
    if d.get("error") == SONUCSUZ:
        d["sonucsuz"] = True
        return d
    cases, oran = d.get("cases"), d.get("pass_rate")
    if isinstance(cases, int) and isinstance(oran, (int, float)):
        gecen = round(cases * float(oran))
        d.update(toplam=cases, gecen=gecen, kalan=cases - gecen)
    return d


def _ozet(t: Any) -> str:
    kod = getattr(getattr(t, "sonuc", None), "error", None)
    if t.durum == "error" and kod in HATA_METINLERI:
        return HATA_METINLERI[kod]
    return t.ozet or ""


def _bilet(t: Any, requirement_id: UUID) -> AgentTestTicket:
    return AgentTestTicket(
        talep_no=t.ticket_id,
        urun_kodu=t.ai_system_id,
        requirement_id=requirement_id,
        durum=t.durum,
        ozet=_ozet(t),
        sonuc=_sonuc(t.sonuc),
        url=t.url,
        simulasyon=bool(t.simulasyon),
        guncelleme=t.guncelleme,
    )


def baslat(
    ap: ApKurulum, ai_system_id: str, requirement_id: UUID, gereksinim: Mapping[str, Any]
) -> AgentTestTicket:
    from tp_core.integrations.agent_probe.guard.istemci import istemci
    from tp_core.vendor.ap_contracts import evaluation as ev

    anahtar = str(gereksinim.get("jira_key") or "")
    if not _JIRA_ANAHTARI.fullmatch(anahtar):
        raise AjanTestiKullanilamaz(
            "Agent Probe ajan testi Jira anahtarlı gereksinim ister (serbest metin desteklenmez)."
        )
    yerel = str(gereksinim.get("locale") or "tr")
    try:
        istek = ev.AgentTestCreateRequest(
            ai_system_id=ai_system_id,
            requirement_ref=ev.RequirementRef(key=anahtar, id=str(requirement_id)),
            content_hash=str(gereksinim.get("content_hash") or ""),
            locale=yerel if _YEREL.fullmatch(yerel) else "tr",
        )
    except ValueError as exc:  # sözleşme deseni (ai_system_id / content_hash): AP'ye gidilmez
        raise AjanTestiKullanilamaz("Ajan testi isteği sözleşmeye uymuyor") from exc
    bilet = istemci().agent_test_create(ap, istek)
    if bilet.requirement_ref.key != anahtar or bilet.ai_system_id != ai_system_id:
        raise AjanTestiKullanilamaz("Agent Probe başka bir gereksinimin biletini döndürdü")
    return _bilet(bilet, requirement_id)


def sorgula(ap: ApKurulum, ticket_id: str, requirement_id: UUID | None) -> AgentTestTicket:
    from tp_core.integrations.agent_probe.guard.istemci import istemci

    t = istemci().agent_test_get(ap, ticket_id)
    rid = requirement_id
    if rid is None and t.requirement_ref.id:
        try:
            rid = UUID(t.requirement_ref.id)
        except ValueError:
            rid = None
    if rid is None:
        raise AjanTestiKullanilamaz("ajan testi biletinde gereksinim kimliği yok")
    return _bilet(t, rid)
