"""AP kurulum görünümü (K/H adaptörü): legacy env anahtarları ve Home `installs.ap` bloğu."""

from __future__ import annotations

import json

import pytest

from tp_core.integrations.agent_probe import ap_kurulum as k


def _env(**kw: str) -> dict[str, str]:
    return {getattr(k, f"ANAHTAR_{a.upper()}"): v for a, v in kw.items()}


def test_onaysiz_proje_her_zaman_off() -> None:
    g = k.ayristir("p", _env(state="enforce", url="https://ap.example"))
    assert g.state == "off" and not g.guard_acik and g.kanal_modu("tp.assistant") == "off"


def test_bilinmeyen_state_off() -> None:
    g = k.ayristir("p", _env(state="tam", onay="true", url="https://ap"))
    assert g.state == "off"


@pytest.mark.parametrize(
    ("state", "modes", "sistem", "beklenen"),
    [
        ("shadow", {}, "tp.assistant", "shadow"),
        ("enforce", {}, "tp.assistant", "enforce"),
        (
            "enforce_partial",
            {"tp.requirement_review": "enforce"},
            "tp.requirement_review",
            "enforce",
        ),
        ("enforce_partial", {"tp.requirement_review": "enforce"}, "tp.assistant", "shadow"),
        ("enforce", {"tp.assistant": "shadow"}, "tp.assistant", "shadow"),
    ],
)
def test_kanal_modu(state: str, modes: dict, sistem: str, beklenen: str) -> None:
    g = k.ayristir(
        "p", _env(state=state, onay="1", url="https://ap/", modes=json.dumps(modes)), "abcdef012345"
    )
    assert g.guard_acik and g.ap_url == "https://ap"
    assert g.kanal_modu(sistem) == beklenen


def test_case_audit_modu() -> None:
    g = k.ayristir("p", _env(onay="1", url="https://ap", modes='{"tp.case_audit": "on"}'))
    assert g.case_audit_ap and g.state == "off"


def test_bozuk_json_yok_sayilir() -> None:
    g = k.ayristir("p", _env(onay="1", url="https://ap", modes="{bozuk", ai_systems="[x"))
    assert g.modes == {} and g.ai_systems == ()


def _cfg(ap: dict | None, **ek: object) -> dict:
    ham: dict = {"org": {"oid": "0123456789ab"}, "project": {"pid": "abcdef012345"}}
    if ap is not None:
        ham["installs"] = {"ap": ap}
    ham.update(ek)
    return ham


def test_installs_blogu_okunur() -> None:
    g = k.installs_ayristir(
        "abcdef012345",
        _cfg(
            {
                "state": "enforce_partial",
                "modes": {"tp.assistant": "enforce", "tp.case_audit": "on"},
                "consent": True,
                "observed_state": "active",
                "guard_endpoint": "https://ap.example/v1/guard",
                "eval_endpoint": "https://ap.example/v1/eval",
            }
        ),
    )
    assert g is not None
    assert g.state == "enforce_partial" and g.org_id == "0123456789ab"
    assert g.ap_url == "https://ap.example" and g.eval_url == "https://ap.example"
    assert g.kanal_modu("tp.assistant") == "enforce" and g.case_audit_ap


def test_installs_onaysiz_ya_da_legacy_off() -> None:
    a = k.installs_ayristir(
        "p", _cfg({"state": "shadow", "consent": False, "guard_endpoint": "https://a/v1/guard"})
    )
    b = k.installs_ayristir("p", _cfg({"state": "on", "source": "legacy"}))
    assert a is not None and a.state == "off"
    assert b is not None and b.state == "off"


def test_https_olmayan_uc_yok_sayilir() -> None:
    g = k.installs_ayristir(
        "p", _cfg({"state": "shadow", "consent": True, "guard_endpoint": "http://kotu/v1/guard"})
    )
    assert g is not None and g.ap_url is None and not g.guard_acik


def test_installs_yoksa_none_ve_ai_systems_k_seridinden() -> None:
    assert k.installs_ayristir("p", _cfg(None)) is None
    g = k.installs_ayristir(
        "p",
        _cfg(
            None,
            installs={},
            project={
                "pid": "p",
                "ai_systems": [
                    {"id": "tp-assistant", "ad": "TP", "linked": True},
                    {"id": "bayi-bot", "ad": "Bayi"},
                ],
            },
        ),
    )
    assert g is not None and [s.id for s in g.ai_systems] == ["tp-assistant", "bayi-bot"]
    assert g.tp_assistant_bagli


def test_ai_systems_k_alanindan_values_bicimi_ve_legacy_yalniz_yedek() -> None:
    """Entegrasyon: K alanı `values["project.ai_systems"]` gerçek kaynaktır; legacy env yalnız
    alan yoksa kullanılır (var olan boş liste legacy'yi ezmez)."""
    yedek = k.ayristir(
        "p",
        _env(ai_systems='[{"id": "legacy-bot"}]', tp_asistan_bagli="1"),
    )
    g = k.installs_ayristir(
        "p",
        _cfg(
            {"state": "shadow", "consent": True, "guard_endpoint": "https://ap/v1/guard"},
            values={
                "project.ai_systems": [
                    {
                        "id": "tp-assistant",
                        "name": "Testing Probe Asistanı",
                        "kind": "tp_assistant",
                    },
                    {
                        "id": "bayi-bot",
                        "name": "Bayi",
                        "kind": "http",
                        "public": {"description": "Bayi portalı"},
                    },
                ]
            },
        ),
        yedek,
    )
    assert g is not None and [s.id for s in g.ai_systems] == ["tp-assistant", "bayi-bot"]
    assert g.ai_sistemi("bayi-bot").ad == "Bayi" and g.ai_sistemi("bayi-bot").tur == "http"
    assert g.ai_sistemi("bayi-bot").aciklama == "Bayi portalı"
    assert g.tp_assistant_bagli
    # Home alanı var ama tp-assistant kaydı yok → bağlı değil (legacy env "1" olsa da).
    h = k.installs_ayristir("p", _cfg(None, installs={}, values={"project.ai_systems": []}), yedek)
    assert h is not None and h.ai_systems == () and not h.tp_assistant_bagli
    # Açık linked:false → bağlı değil.
    i = k.installs_ayristir(
        "p", _cfg(None, values={"project.ai_systems": [{"id": "tp-assistant", "linked": False}]})
    )
    assert i is not None and not i.tp_assistant_bagli
    # AP owner bağlantıyı kapattı → asistan kanalı off, diğer kanallar etkilenmez.
    ayrik = k.installs_ayristir(
        "p",
        _cfg(
            {"state": "shadow", "consent": True, "guard_endpoint": "https://ap/v1/guard"},
            values={"project.ai_systems": [{"id": "tp-assistant", "linked": False}]},
        ),
    )
    assert ayrik is not None and ayrik.tp_assistant_ayrik and ayrik.guard_acik
    assert ayrik.kanal_modu("tp.assistant") == "off"
    assert ayrik.kanal_modu("tp.requirement_review") == "shadow"
    # İşaret yoksa (varsayılan) ayrık değil.
    assert not g.tp_assistant_ayrik and g.kanal_modu("tp.assistant") == "shadow"
    # Home alanı yok → legacy yedek.
    j = k.installs_ayristir("p", _cfg(None, installs={}), yedek)
    assert j is not None and [s.id for s in j.ai_systems] == ["legacy-bot"] and j.tp_assistant_bagli


def test_home_kaynagi_k_okuyucusuyla_ayni_etkin_configi_okur(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`HomeInstallsKaynagi` ile K'nin `home_config.installs` okuyucusu tek `durum.etkin`
    çağrısından (aynı istemci/önbellek) beslenir; görünümleri tutarlıdır."""
    from types import SimpleNamespace

    from tp_core.home_config import durum, installs

    ham = _cfg(
        {"state": "enforce", "consent": True, "guard_endpoint": "https://ap/v1/guard"},
        values={"project.ai_systems": [{"id": "tp-assistant", "kind": "tp_assistant"}]},
    )
    cagri: list[str | None] = []

    def etkin(pid: str | None = None) -> SimpleNamespace:
        cagri.append(pid)
        return SimpleNamespace(ham=ham, installs=ham["installs"])

    monkeypatch.setattr(durum, "etkin", etkin)

    class Yedek:
        def oku(self, pid: str) -> k.ApKurulum:
            return k.ApKurulum(pid=pid)

    g = k.HomeInstallsKaynagi(Yedek()).oku("abcdef012345")
    v = installs.installs_ap("abcdef012345")
    assert g.state == v["state"] == "enforce" and g.onay == v["consent"]
    assert g.tp_assistant_bagli and installs.ai_systems("abcdef012345")[0]["id"] == "tp-assistant"
    assert cagri == ["abcdef012345"] * 3


def test_home_kaynagi_home_config_yoksa_env_e_duser(monkeypatch: pytest.MonkeyPatch) -> None:
    class Yedek:
        def oku(self, pid: str) -> k.ApKurulum:
            return k.ApKurulum(pid=pid, state="shadow", onay=True, ap_url="https://legacy")

    from tp_core.home_config import durum

    monkeypatch.setattr(durum, "etkin", lambda pid=None: None)
    assert k.HomeInstallsKaynagi(Yedek()).oku("p").ap_url == "https://legacy"


def test_kurulum_okuma_hatasi_off() -> None:
    class Bozuk:
        def oku(self, pid: str) -> k.ApKurulum:
            raise RuntimeError("x")

    k.kaynak_ayarla(Bozuk())
    try:
        assert k.kurulum("p").state == "off"
    finally:
        k.kaynak_ayarla(None)


def test_l5_home_tp_ap_kurulu_degil(monkeypatch: pytest.MonkeyPatch) -> None:
    """L5 (Home + TP, AP kurulu değil): Home etkin config'inde `installs.ap` yok, AI sistemleri
    listesinde tp-assistant yok. Legacy env'de AP anahtarları dolu olsa bile Home görünümü
    kazanır: Guard `tp` (Temel güvenlik), ajan testi `yok`, asistan AP'ye bağlı değil."""
    from types import SimpleNamespace

    from tp_core.home_config import durum, installs
    from tp_core.integrations.agent_probe import ajan_testi
    from tp_core.integrations.agent_probe.guard.kip import guard_kipi

    for ad in ("TP_AGENT_PROBE", "TP_DEMO_MODE"):
        monkeypatch.delenv(ad, raising=False)
    monkeypatch.setattr("tp_core.integrations.agent_probe.guard.kip.model_kipi", lambda: "live")
    ham = _cfg(
        None,
        installs={"tp": {"state": "active"}},
        values={"project.ai_systems": [{"id": "bayi-bot", "name": "Bayi", "kind": "http"}]},
    )
    monkeypatch.setattr(
        durum, "etkin", lambda pid=None: SimpleNamespace(ham=ham, installs=ham["installs"])
    )

    class LegacyDolu:
        def oku(self, pid: str) -> k.ApKurulum:
            return k.ayristir(
                pid,
                _env(state="enforce", onay="1", url="https://ap.legacy", tp_asistan_bagli="1"),
            )

    g = k.HomeInstallsKaynagi(LegacyDolu()).oku("abcdef012345")
    assert not g.ap_kurulu and g.state == "off" and not g.tp_assistant_bagli
    assert [s.id for s in g.ai_systems] == ["bayi-bot"]
    assert guard_kipi("abcdef012345", gateway_mode="live", ap=g) == "tp"
    assert ajan_testi.kaynak("abcdef012345", ap=g) == "yok"
    assert installs.installs_ap("abcdef012345")["kurulu"] is False
    assert not installs.ap_etkin("abcdef012345")


# ------------------------------------------------------------------ kod-tur1 Ö12 / Ö14


def test_home_kipinde_legacy_yedek_kapali(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ö12/K5: CONFIG_SOURCE=home iken Home config yoksa legacy env okunmaz (görünüm off)."""
    from tp_core.home_config import durum

    class Yedek:
        def oku(self, pid: str) -> k.ApKurulum:
            raise AssertionError("home kipinde legacy okunmamalı")

    monkeypatch.setattr(k, "_home_kipi", lambda: True)
    monkeypatch.setattr(durum, "etkin", lambda pid=None: None)
    g = k.HomeInstallsKaynagi(Yedek()).oku("p")
    assert g.state == "off" and not g.ap_kurulu


def test_home_kipinde_audience_installs_ten(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from tp_core.home_config import durum

    ham = _cfg(
        {
            "state": "shadow",
            "consent": True,
            "guard_endpoint": "https://ap/v1/guard",
            "audience": "ap-aud",
            "on_unavailable": "defer_then_open",
        },
        values={"project.ai_systems": [{"id": "bayi-bot", "kind": "http"}]},
    )
    monkeypatch.setattr(k, "_home_kipi", lambda: True)
    monkeypatch.setattr(durum, "etkin", lambda pid=None: SimpleNamespace(ham=ham))
    g = k.HomeInstallsKaynagi().oku("p")
    assert g.audience == "ap-aud" and g.on_unavailable == "defer_then_open"


def test_g3_gocu_eksikse_legacy_urunler_ezilmez(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from tp_core.home_config import durum

    ham = _cfg(
        None, values={"project.ai_systems": [{"id": "tp-assistant", "kind": "tp_assistant"}]}
    )
    monkeypatch.setattr(k, "_home_kipi", lambda: True)
    monkeypatch.setattr(durum, "etkin", lambda pid=None: SimpleNamespace(ham=ham))
    monkeypatch.setattr(
        "tp_core.proje.ayar.ayar",
        lambda ad, pid=None: (
            '[{"id": "bayi-bot", "ad": "Bayi"}]' if ad == k.ANAHTAR_AI_SYSTEMS else None
        ),
    )
    sinyal: list = []
    monkeypatch.setattr(k, "_denetim_sinyali", lambda pid, eylem, ozet: sinyal.append(eylem))
    g = k.HomeInstallsKaynagi().oku("p")
    assert [s.id for s in g.ai_systems] == ["tp-assistant", "bayi-bot"]
    assert sinyal == ["agent_probe.g3_gocu_eksik"]


def test_okuma_hatasinda_son_basarili_gorunum(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ö12: görünüm okunamazsa Guard sessizce kapanmaz — LKG + denetim sinyali."""
    sinyal: list = []
    monkeypatch.setattr(k, "_denetim_sinyali", lambda pid, eylem, ozet: sinyal.append(eylem))

    class Degisken:
        bozuk = False

        def oku(self, pid: str) -> k.ApKurulum:
            if self.bozuk:
                raise ValueError("beklenmeyen modes biçimi")
            return k.ApKurulum(pid=pid, state="enforce", onay=True, ap_url="https://ap")

    kaynak = Degisken()
    k.kaynak_ayarla(kaynak)
    try:
        assert k.kurulum("p").state == "enforce"
        kaynak.bozuk = True
        assert k.kurulum("p").state == "enforce"
        assert sinyal == ["agent_probe.guard_dusus"]
        assert k.kurulum("q").state == "off"  # LKG yok → Temel paket
    finally:
        k.kaynak_ayarla(None)
