"""Projedeki ürün kurulumları — Home etkin config `installs` bloğu (AP-ÜRÜNLEŞTİRME L4, §8.0.3).

TP, Agent Probe'un varlığını ve modunu YALNIZ buradan öğrenir: `installs` bir registry anahtarı
değildir, env görünümüne (legacy adlar) girmez; elle girilen ya da env'den okunan ürünler arası
ayar yoktur. Okuma proje bazındadır (`pid`; verilmezse bağlamdaki, o da yoksa varsayılan proje —
`durum.etkin` kuralı).

Tazelik: değer `durum`'un bellekteki etkin config'inden okunur; `durum` her projeyi
`TP_CONFIG_YENILEME_S` (varsayılan 60 sn, ETag'li) aralıkla yeniler. Böylece Home'da değişen
Guard kipi ya da kurulum durumu ≤60 sn içinde, yeniden başlatma olmadan etkilidir (§8.0.4 kabul:
"çalışma anında etkili anahtarlar … installs ≤60 sn"). Okuma ağ çağrısı yapmaz (istek yolunda
gecikme yok); ilk erişimde varsayılan dışındaki proje bir kez eşzamanlı yüklenir (`durum.etkin`).

Fail-closed: Home config yok (env kipi), proje reddedildi ya da yanıtta `installs` yok →
`installs_ap()` `state="off"` döner (AP'ye gidilmez; TP'nin temel güvenlik paketi sürer). Home+TP
kombinasyonu (L5): AP projede kurulu değilken `installs.ap` hiç yoktur → `off`, `kurulu=False`.

Değer içermez: blokta sır yoktur (Home `installs_block` heartbeat ve sır taşımaz).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from tp_core.home_config import durum

# Home `installs.derived_state` (AP): off | shadow | enforce_partial | enforce.
AP_DURUMLARI = frozenset({"off", "shadow", "enforce_partial", "enforce"})


def installs(pid: str | None = None) -> Mapping[str, Any]:
    """Projenin `installs` bloğu (`{tp: {...}, ap: {...}}`); Home config yoksa `{}`."""
    cfg = durum.etkin(pid)
    return {} if cfg is None else cfg.installs


def installs_ap(pid: str | None = None) -> dict[str, Any]:
    """Projenin Agent Probe kurulum görünümü (salt okunur, normalize):

    `{kurulu, state, modes, observed_state, desired_state, consent, guard_endpoint,
    eval_endpoint, install_id, generation, source}`. `state` Home'un türettiği durumdur; blok
    yoksa ya da tanınmayan değerse `off`. `modes` yalnız metin→metin çiftleri (Guard kip
    anahtarları; çalışma anında etkili). `consent` yalnız `True` ise doğru."""
    return ap_blogu(installs(pid).get("ap"))


def ai_systems_ham(cfg_ham: Mapping[str, Any]) -> list[Mapping[str, Any]] | None:
    """Etkin config yanıtındaki `project.ai_systems` (Home `values["project.ai_systems"]`,
    `derived`; öğe `{id, name, kind, endpoint, auth_type, public, secrets, ...}`). Eski biçim
    `project.ai_systems[]` de okunur. Alan hiç yoksa `None` (çağıran legacy yedeğe düşer); varsa
    yalnız `id`'si metin olan öğeler döner (boş liste = projede AI sistemi yok)."""
    values = cfg_ham.get("values")
    liste = values.get("project.ai_systems") if isinstance(values, Mapping) else None
    if not isinstance(liste, list):
        proje = cfg_ham.get("project")
        liste = proje.get("ai_systems") if isinstance(proje, Mapping) else None
    if not isinstance(liste, list):
        return None
    return [s for s in liste if isinstance(s, Mapping) and isinstance(s.get("id"), str)]


def ai_systems(pid: str | None = None) -> list[Mapping[str, Any]] | None:
    """Projenin AI sistemleri (`ai_systems_ham`); Home config yoksa `None`."""
    cfg = durum.etkin(pid)
    return None if cfg is None else ai_systems_ham(cfg.ham)


def ap_blogu(blok: Any) -> dict[str, Any]:
    """`installs.ap` bloğunun normalize görünümü (`installs_ap` ve AP kurulum adaptörü ortak)."""
    if not isinstance(blok, Mapping):
        return {
            "kurulu": False,
            "state": "off",
            "modes": {},
            "observed_state": None,
            "desired_state": None,
            "consent": False,
            "guard_endpoint": None,
            "eval_endpoint": None,
            "install_id": None,
            "generation": None,
            "source": None,
        }
    state = str(blok.get("state") or "off").strip().lower()
    if state not in AP_DURUMLARI:
        state = "off"
    modlar = blok.get("modes")
    modes = (
        {str(k): v for k, v in modlar.items() if isinstance(k, str) and isinstance(v, str)}
        if isinstance(modlar, Mapping)
        else {}
    )

    def _metin(ad: str) -> str | None:
        v = blok.get(ad)
        return str(v) if isinstance(v, str) and v else None

    gen = blok.get("generation")
    return {
        "kurulu": True,
        "state": state,
        "modes": modes,
        "observed_state": _metin("observed_state"),
        "desired_state": _metin("desired_state"),
        "consent": blok.get("consent") is True,
        "guard_endpoint": _metin("guard_endpoint"),
        "eval_endpoint": _metin("eval_endpoint"),
        "install_id": _metin("install_id"),
        "generation": gen if isinstance(gen, int) and not isinstance(gen, bool) else None,
        "source": _metin("source"),
    }


def ap_etkin(pid: str | None = None) -> bool:
    """AP bu projede kurulu, kapalı değil ve veri işleme onayı verilmiş mi?"""
    v = installs_ap(pid)
    return bool(v["kurulu"] and v["state"] != "off" and v["consent"])
