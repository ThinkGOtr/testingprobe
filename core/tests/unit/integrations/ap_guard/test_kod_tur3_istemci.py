"""Kod review tur 3 (güvenlik T3-Ö4): `403 cross_org` / `invalid_caller` / SA uyuşmazlığı kalıcı
yanlış yapılandırmadır — Home bildirimi, devre sayımı ve devre açıkken aynı kodla
`ApYapilandirmaHatasi` (erişilemezlik değil)."""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

from tp_core.integrations.agent_probe.guard import istemci as ist

from .test_kod_tur2_istemci import AP, _istek, _jwt


def _istemci(kod: str, token=lambda aud: "tok"):
    s: dict = {"n": 0, "bildirim": []}

    def h(req: httpx.Request) -> httpx.Response:
        s["n"] += 1
        return httpx.Response(403, json={"error": kod})

    c = ist.HttpAgentProbe(
        token=token,
        transport=httpx.MockTransport(h),
        devre_acildi=lambda p: None,
        yapilandirma_bildirimi=lambda p, d, k: s["bildirim"].append((p, d, k)),
    )
    return c, s


@pytest.mark.parametrize("kod", ["cross_org", "invalid_caller"])
def test_yanlis_yapilandirma_bildirim_devre_ve_kod_korunur(kod: str) -> None:
    c, s = _istemci(kod)
    for _ in range(ist.DEVRE_ESIGI):
        with pytest.raises(ist.ApYapilandirmaHatasi) as e:
            c.check(AP, _istek(1200))
        assert e.value.kod == kod and e.value.durum == 403
    assert s["bildirim"] == [(AP.pid, 403, kod)] * ist.DEVRE_ESIGI
    assert c.devre_acik(AP.pid)
    # Devre açıkken AP'ye gidilmez; hata erişilemezlik DEĞİL, aynı yapılandırma kodu.
    with pytest.raises(ist.ApYapilandirmaHatasi) as e:
        c.check(AP, _istek(1200))
    assert e.value.kod == kod and not isinstance(e.value, ist.ApErisilemez)
    assert s["n"] == ist.DEVRE_ESIGI


def test_sa_uyusmazligi_bildirimi_ve_sa_mismatch_kodu() -> None:
    tp_sa = "tp-0123456789ab-run@plat.iam.gserviceaccount.com"
    ap = replace(AP, tp_sa=tp_sa)
    c, s = _istemci("cross_org", token=lambda aud: _jwt("tp-vm-run@eski.iam.gserviceaccount.com"))
    with pytest.raises(ist.ApYapilandirmaHatasi) as e:
        c.check(ap, _istek(1200))
    assert e.value.kod == "sa_mismatch"
    # Ön denetim (istek öncesi, süreçte bir kez) + AP 403 yanıtı.
    assert s["bildirim"] == [(ap.pid, 403, "sa_mismatch"), (ap.pid, 403, "sa_mismatch")]
    with pytest.raises(ist.ApYapilandirmaHatasi):
        c.check(ap, _istek(1200))
    assert len([b for b in s["bildirim"] if b[2] == "sa_mismatch"]) == 3


def test_baska_403_devre_saymaz_bildirim_yok() -> None:
    c, s = _istemci("consent_missing")
    for _ in range(ist.DEVRE_ESIGI + 1):
        with pytest.raises(ist.ApYarisi):
            c.check(AP, _istek(1200))
    assert not c.devre_acik(AP.pid) and s["bildirim"] == []


def test_basari_yanlis_yapilandirma_nedenini_temizler() -> None:
    durum = {"kod": 403}

    def h(req: httpx.Request) -> httpx.Response:
        if durum["kod"] == 403:
            return httpx.Response(403, json={"error": "cross_org"})
        raise httpx.ConnectError("yok")

    saat = {"t": 0.0}
    c = ist.HttpAgentProbe(
        token=lambda aud: "tok",
        transport=httpx.MockTransport(h),
        saat=lambda: saat["t"],
        devre_acildi=lambda p: None,
        yapilandirma_bildirimi=lambda p, d, k: None,
    )
    for _ in range(ist.DEVRE_ESIGI):
        with pytest.raises(ist.ApYapilandirmaHatasi):
            c.check(AP, _istek(1200))
    saat["t"] += ist.DEVRE_SURESI_S + 1  # devre kapandı; artık ağ hatası
    durum["kod"] = 0
    for _ in range(ist.DEVRE_ESIGI):
        with pytest.raises(ist.ApErisilemez):
            c.check(AP, _istek(1200))
    with pytest.raises(ist.ApErisilemez) as e:
        c.check(AP, _istek(1200))
    assert e.value.kod == "circuit_open"
