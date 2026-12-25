#!/usr/bin/env bash
#
# render-diagrams.sh - render the Mermaid sources in docs/assets/ to PNG
# figures (ED-35). The .mmd files are the editable sources; the .png files are
# committed figures embedded in docs/SYSTEM_DESIGN.md.
#
# Usage (from the repository root):
#   ./scripts/render-diagrams.sh [file1.mmd file2.mmd ...]   # subset
#   ./scripts/render-diagrams.sh                              # all sources
#
# Requires: npx (Node 18+), a Chrome/Chromium binary (system or puppeteer
# cache). Output: docs/assets/<name>.png at 2x scale, white background.
#
set -euo pipefail

cd "$(dirname "$0")/.."
ASSETS="docs/assets"
TMP_ROOT="${TMPDIR:-/tmp}"
PUPPETEER_CFG="$(mktemp "${TMP_ROOT%/}/rsa-puppeteer-XXXXXX.json")"
trap 'rm -f "${PUPPETEER_CFG}"' EXIT

# Work under the project sandbox for external tooling (no global installs).
printf '{\n  "executablePath": null,\n  "args": ["--no-sandbox", "--disable-setuid-sandbox"]\n}\n' > "${PUPPETEER_CFG}"

files=("${@}")
if [[ ${#files[@]} -eq 0 ]] || [[ -z "${files[0]}" ]]; then
  mapfile -t files < <(find "${ASSETS}" -maxdepth 1 -name '*.mmd' | sort)
fi

if ! command -v npx >/dev/null 2>&1; then
  echo "[render] npx not found (Node 18+ required)" >&2
  exit 1
fi

status=0
for src in "${files[@]}"; do
  name="$(basename "${src}" .mmd)"
  out="${ASSETS}/${name}.png"
  echo "[render] ${src} -> ${out}"
  if ! npx -y @mermaid-js/mermaid-cli@11 -p "${PUPPETEER_CFG}" \
        -i "${src}" -o "${out}" -b white -s 2 2>&1 | grep -vE '^( INFO|DEBUG)'; then
    echo "[render] FAILED: ${src}" >&2
    status=1
  fi
done

# Verify every expected figure exists and is a real PNG.
for src in "${ASSETS}"/*.mmd; do
  name="$(basename "${src}" .mmd)"
  out="${ASSETS}/${name}.png"
  if [[ ! -s "${out}" ]] || ! file "${out}" | grep -q 'PNG image'; then
    echo "[render] missing or invalid figure: ${out}" >&2
    status=1
  fi
done

if [[ "${status}" -eq 0 ]]; then
  echo "[render] all figures rendered and verified"
fi
exit "${status}"
