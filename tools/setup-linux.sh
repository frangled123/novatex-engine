#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Explicit provisioning for a disposable Debian/Ubuntu workspace.
set -eu
if [ "$(id -u)" -ne 0 ]; then
  echo 'Run as root in a disposable development container.' >&2
  exit 2
fi
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends python3 python3-venv poppler-utils ca-certificates curl \
  texlive-luatex texlive-latex-recommended texlive-pictures texlive-lang-chinese \
  texlive-lang-japanese lmodern fonts-texgyre
if ! kpsewhich XITSMath-Regular.otf >/dev/null 2>&1; then
  target="$(kpsewhich -var-value=TEXMFLOCAL)/fonts/opentype/public/xits"
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  cd "$work"
  base=https://raw.githubusercontent.com/aliftype/xits/e2c551983514dfb5e95cf5e6e5754ba9bae4a367
  for asset in OFL.txt XITSMath-Regular.otf XITSMath-Bold.otf; do
    curl -fsSL --retry 3 "$base/$asset" -o "$asset"
  done
  sha256sum -c - <<'CHECKSUM'
3025792adb0b7072ace08bf5726d341de32f2254612ddec6dd98271a8dd29689  XITSMath-Regular.otf
ca2afae05beb0cfb3e8f006c1e4ff01d994c1a56c23c27e7e48bba381f6925d3  XITSMath-Bold.otf
10c83acb7bf240c6e263906e0905c8e419f3483c89141e83243465c221d322ad  OFL.txt
CHECKSUM
  install -d "$target"
  install -m 644 OFL.txt XITSMath-Regular.otf XITSMath-Bold.otf "$target/"
  mktexlsr
fi
kpsewhich XITSMath-Regular.otf
lualatex --version | head -1
