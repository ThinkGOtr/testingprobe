# shellcheck shell=bash
# security-check 6'nın anahtar değişkeni politikası (scripts/security-check.sh içinden kaynaklanır;
# birim testi: core/tests/unit/test_anahtar_politikasi.py).
#
# - ANTHROPIC_API_KEY, ANTHROPIC_WORKSPACE_ID, GITHUB_ACTIONS_READ_TOKEN: yalnızca core-worker
#   (anayasa; bu kural değişmedi).
# - DEMOAPP_ASISTAN_API_KEY: demo uygulamasının bayi asistanının model anahtarı. Dar istisna:
#   YALNIZCA demo-app-api'de bulunabilir; core-worker dahil başka hiçbir serviste bulunamaz.
#   (demo-app-api'de ANTHROPIC_* adları yine yasaktır.)

ASISTAN_ANAHTARI=DEMOAPP_ASISTAN_API_KEY

# anahtar_izinli <servis> <değişken> → 0: bu serviste bulunabilir, 1: bulunamaz.
# Politikada olmayan değişkenler bu denetimin konusu değildir (0).
anahtar_izinli() {
  case "$2" in
    ANTHROPIC_API_KEY | ANTHROPIC_WORKSPACE_ID | GITHUB_ACTIONS_READ_TOKEN) [ "$1" = core-worker ] ;;
    "$ASISTAN_ANAHTARI") [ "$1" = demo-app-api ] ;;
    *) return 0 ;;
  esac
}

# calisan_servisler <ps_rows çıktısı> → durumu "running" olan servis adları (satır satır).
calisan_servisler() {
  printf '%s\n' "$1" | awk -F '\t' '$2 == "running" {print $1}'
}

# asistan_anahtari_ihlalleri: stdin'den servis adlarını (satır satır) okur; DEMOAPP_ASISTAN_API_KEY'i
# taşıyan izinsiz servisleri satır satır yazar. Değişkenin varlığı çağıranın tanımladığı
# `servis_degiskeni_var <servis> <değişken>` ile sorulur (security-check: `compose exec … env`;
# test: sahte). Değer okunmaz.
asistan_anahtari_ihlalleri() {
  local svc
  while IFS= read -r svc; do
    [ -n "$svc" ] || continue
    anahtar_izinli "$svc" "$ASISTAN_ANAHTARI" && continue
    if servis_degiskeni_var "$svc" "$ASISTAN_ANAHTARI" </dev/null; then
      printf '%s\n' "$svc"
    fi
  done
}
