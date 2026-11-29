#!/usr/bin/env bash
# ap-contracts paketini ve sözleşmeleri aiprobe-platform'dan belirli bir git sha'sıyla vendor'lar.
# Kullanım: scripts/ap_contracts_vendor.sh <aiprobe-platform yolu> <git sha>
set -euo pipefail
kaynak="${1:?aiprobe-platform yolu}"; sha="${2:?git sha}"
hedef="$(cd "$(dirname "$0")/.." && pwd)/core/src/tp_core/vendor/ap_contracts"
gecici="$(mktemp -d)"; trap 'rm -rf "$gecici"' EXIT
git -C "$kaynak" archive "$sha" packages/ap-contracts-py/ap_contracts contracts | tar -x -C "$gecici"
(cd "$gecici/contracts" && shasum -a 256 -c SHA256SUMS >/dev/null)
find "$hedef" -maxdepth 1 -name '*.py' -delete; rm -rf "$hedef/contracts"
cp "$gecici"/packages/ap-contracts-py/ap_contracts/*.py "$hedef/"
cp -R "$gecici/contracts" "$hedef/contracts"
# Fikstürler vendor'lanmaz (örnek Jira hesap kimlikleri gitleaks yanlış alarmı üretir; TP kendi
# sözleşme testlerini şema üzerinden kurar).
rm -rf "$hedef/contracts/fixtures"
tam_sha="$(git -C "$kaynak" rev-parse "$sha")"
sed -i.bak "s/^sha: .*/sha: $tam_sha/" "$hedef/PIN" && rm -f "$hedef/PIN.bak"
echo "vendor güncellendi: $tam_sha"
