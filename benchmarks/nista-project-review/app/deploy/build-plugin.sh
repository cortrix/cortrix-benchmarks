#!/usr/bin/env bash
# Build the DeepSeek Harness plugin (four read-only tools) and install it into the pm-review profile.
#
#   PM_ROOT   working root (default ./pm-root); the Harness home is $PM_ROOT/data/dsh-home
#   DSH_BIN   the dsh command from the Python environment that has the Harness installed (default dsh)
# Needs Node.js 22.21.1 or later and the Harness CLI on PATH.
set -euo pipefail
root="$(mkdir -p "${PM_ROOT:-./pm-root}" && cd "${PM_ROOT:-./pm-root}" && pwd)"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dsh="${DSH_BIN:-dsh}"
export DSH_HOME="$root/data/dsh-home"
node "$here/dsh/build.mjs"
cd "$here/dsh"
if command -v sha256sum >/dev/null; then sum=(sha256sum); else sum=(shasum -a 256); fi
digest=$("${sum[@]}" package.json bundle.patch.yml pm-tools.mjs | "${sum[@]}" | cut -d ' ' -f 1)
bundle="$root/vendor/dsh-bundles/$digest"
mkdir -p "$bundle" "$root/evidence"
cp package.json bundle.patch.yml pm-tools.mjs "$bundle/"
# Start from the shipped sdk-minimal profile (no shell, editor, web or delegation tools of the full base), then add the plugin.
# --from-default-profile replaces an existing pm-review profile, so this script can be run again.
"$dsh" --profile pm-review --from-default-profile sdk-minimal --dump-config > /dev/null
"$dsh" plugin --profile pm-review add "file:$bundle"
"$dsh" --profile pm-review --patch "$here/dsh/pm-review.patch.yml" --dump-config > "$root/evidence/dsh-effective-profile.yml"
printf '%s\n' "$digest" > "$root/evidence/dsh-plugin.sha256"
