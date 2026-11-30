"""Açılış: compose'un okuduğu env dosyasına Home etkin config'ini işler (yalnız standart kütüphane).

    PYTHONPATH=core/src python3 -m tp_core.home_config --env-dosyasi .env --lkg <yol>

Dosyadaki `CONFIG_SOURCE` `home` değilse hiçbir şey yapmaz (çıkış 0). `home` iken Home erişilemezse
LKG kullanılır; o da yoksa (ya da TP_HOME_PROJECT / Home adresi eksikse) çıkış kodu
`CIKIS_HOME_YOK` (3). Home 403/404 ile REDDEDERSE (proje/ürün erişimi yok) LKG kullanılmaz,
yine `CIKIS_HOME_YOK`. Her iki durumda açılış betiği DURUR — `home` kipinde env'e sessizce
düşmek, Home'da kapatılmış özellikleri / değiştirilmiş hedefleri yok sayardı. Geri dönüş:
`CONFIG_SOURCE=env`.
Kullanım hatası 2. Değer hiçbir zaman yazdırılmaz.

AP-ÜRÜNLEŞTİRME §8.0.4:
- G5: `.env` sırları Home sır aracısından (`TP_SECRET_BROKER=on|off|only`, varsayılan `on`); aracı
  KARARLA reddederse değer yazılmaz (çözülemeyen); uç yok / Home yoksa G9'a kadar doğrudan Secret
  Manager (yalnız `on`).
- G10: `TP_ORTAM=prod` iken `CONFIG_SOURCE=env` reddedilir (`CIKIS_ENV_YASAK`, 4; açık istisna
  `TP_CONFIG_ENV_ISTISNA=ci|replay|eval`).
- L1: Home yokken LKG en çok 24 saat (`TP_LKG_MAX_S`); daha eskiyse env dosyasına
  `TP_BAKIM_KIPI=home_bekleniyor` yazılır: süreçler "AI Probe bekleniyor" bakım kipinde açılır
  (giriş ve yazma kapalı; okuma/sağlık açık), Home dönünce kendiliğinden çıkar.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from tp_core.home_config import yukleyici as y

CIKIS_HOME_YOK = 3
CIKIS_ENV_YASAK = 4


def calistir(
    env_dosyasi: str,
    lkg: str | None,
    *,
    http: y.Http = y.urllib_http,
    kimlik: y.MetadataKimligi | None = None,
) -> int:
    try:
        with open(env_dosyasi, encoding="utf-8") as f:
            taban = f.read()
    except OSError as exc:
        print(f"home-config: env dosyası okunamadı: {exc.strerror}", file=sys.stderr)
        return 2
    env = y.env_metni_coz(taban)
    if y.kaynak(env) != "home":
        ret = y.env_kipi_reddi(env)
        if ret is not None:
            print(f"home-config: HATA {ret} — açılış durduruldu", file=sys.stderr)
            return CIKIS_ENV_YASAK
        print("home-config: CONFIG_SOURCE=env — env dosyası değiştirilmedi")
        return 0
    proje = y.ayar(env, y.PROJE_ENV)
    url, audience = y.home_adresi(env)
    if not proje or not url:
        print(
            "home-config: HATA CONFIG_SOURCE=home ama TP_HOME_PROJECT / AIPROBE_HOME_RUN_URL "
            "eksik — açılış durduruldu (geri dönüş: CONFIG_SOURCE=env)",
            file=sys.stderr,
        )
        return CIKIS_HOME_YOK
    kimlik = kimlik or y.MetadataKimligi(http)
    lkg = lkg or y.ayar(env, y.LKG_ENV) or None
    istemci = y.HomeConfigIstemcisi(url, proje, kimlik.id_token, audience=audience, http=http)
    sonuc = y.Yukleyici(istemci, lkg).yukle()
    if sonuc.kaynak == "reddedildi":
        print(
            f"home-config: HATA Home bu projeye erişimi reddetti ({sonuc.hata}) — LKG "
            "kullanılmadı, açılış durduruldu (proje/ürün atamasını AI Probe'da kontrol edin; "
            "geri dönüş: CONFIG_SOURCE=env)",
            file=sys.stderr,
        )
        return CIKIS_HOME_YOK
    if sonuc.cfg is None:
        print(
            f"home-config: HATA Home erişilemedi ve LKG yok ({sonuc.hata}) — açılış durduruldu "
            "(geri dönüş: CONFIG_SOURCE=env)",
            file=sys.stderr,
        )
        return CIKIS_HOME_YOK
    sir_projesi = y.ayar(env, y.SIR_PROJESI_ENV) or None
    cozucu = y.sir_cozucu_kur(env, proje, kimlik.id_token, kimlik.erisim_tokeni, http=http)
    gorunum = y.env_gorunumu(sonuc.cfg, cozucu, sir_projesi=sir_projesi, taban=env)
    degerler = dict(gorunum.degerler)
    # L1: Home'a ulaşılamadı ve LKG üst sınırdan eski → bakım işareti (Home dönünce süreç kaldırır).
    yas = sonuc.lkg_yasi()
    bakim = yas is not None and yas > y.lkg_ust_sinir_s(env)
    if bakim:
        # Home bloğuna yazılır; önceki açılışın bloğu (işaret dahil) birleştirmede zaten düşer.
        degerler[y.BAKIM_ENV] = y.BAKIM_HOME_BEKLENIYOR
    metin, yazilamayan = y.env_dosyasi_birlestir(taban, degerler, gorunum.kaldirilan)
    y.atomik_yaz(env_dosyasi, metin, 0o600)
    araci = cozucu if isinstance(cozucu, y.SirAracisiCozucu) else None
    print(
        f"home-config: kaynak={sonuc.kaynak} proje={proje} anahtar={len(gorunum.degerler)} "
        f"reddedilen={len(gorunum.reddedilen)} cozulemeyen={len(gorunum.cozulemeyen)} "
        f"yazilamayan={len(yazilamayan)} kaldirilan={len(gorunum.kaldirilan)} "
        f"sir_kaynagi={'araci-' + araci.kip if araci else 'secret-manager'} "
        f"geri_donus={len(araci.geri_donus) if araci else 0}"
    )
    if bakim:
        print(
            f"home-config: UYARI AI Probe'a ulaşılamıyor ve son bilinen config {int(yas or 0)} sn "
            "önce doğrulandı (üst sınır aşıldı): 'AI Probe bekleniyor' bakım kipi (giriş ve yazma "
            "kapalı; okuma/sağlık açık)",
            file=sys.stderr,
        )
    for ad, liste in (
        ("reddedilen", gorunum.reddedilen),
        ("kaldırılan (hedefe bağlı sır)", gorunum.kaldirilan),
        ("çözülemeyen sır (env değeri kaldı)", gorunum.cozulemeyen),
        ("sır aracısı reddi (değer yazılmadı)", araci.reddedilen if araci else []),
        ("sır aracısı geri dönüşü (doğrudan Secret Manager)", araci.geri_donus if araci else []),
        ("yazılamayan", yazilamayan),
    ):
        if liste:
            print(f"home-config: {ad}: {', '.join(sorted(liste))}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tp_core.home_config")
    p.add_argument("--env-dosyasi", required=True)
    p.add_argument("--lkg", default=os.environ.get(y.LKG_ENV) or None)
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="home-config: %(message)s")
    return calistir(a.env_dosyasi, a.lkg)


if __name__ == "__main__":
    sys.exit(main())
