#!/usr/bin/env bash
set -euo pipefail

archives=${1:?Pass the absolute archive directory.}
reports=${2:?Pass the absolute reporting directory.}
template=${3:?Pass vue, react, or vanilla.}
desktop=${4:?Pass wayland or x11.}
mode=${5:?Pass brownfield or isolation.}

shopt -s nullglob
wheels=("$archives"/serpens_desktop-*.whl)
plugins=("$archives"/serpens_notes-*.whl)
generators=("$archives"/create-serpens-*.tgz)
api_archives=("$archives"/serpens-app-api-*.tgz)
cli_archives=("$archives"/serpens-app-cli-*.tgz)
if (( ${#wheels[@]} != 1 || ${#plugins[@]} != 1 || ${#generators[@]} != 1 || ${#cli_archives[@]} != 1 || ${#api_archives[@]} != 1 )); then
    echo "Expected one framework wheel, notes plugin wheel, generator archive, CLI archive and API archive." >&2
    exit 1
fi

logged() {
    local phase=$1
    shift
    bash "$archives/run-with-diagnostics.sh" "$reports/$phase.log" "$@"
}

check_roundtrip() {
    jq -e --arg desktop "$desktop" '
        .desktop == $desktop and (.engine | type == "string" and length > 0) and
        .checks.rendered == true and .checks.startup == "ready" and .checks.message == "Hello, Serpens!" and
        .checks.denied == "PERMISSION_DENIED"
    ' "$1"
}

mkdir -p "$reports"
work=$(mktemp -d "$RUNNER_TEMP/serpens-distribution-smoke.XXXXXX")
cd "$work"
app="serpens-artifact-$template"
if [[ "$template" == vanilla ]]; then
    uv venv --seed --python /usr/bin/python3 "$work/bootstrap"
    logged pip-install "$work/bootstrap/bin/python" -m pip install "${wheels[0]}"
    logged scaffold "$work/bootstrap/bin/serpens" init "$app" --template vanilla \
        --framework-wheel "${wheels[0]}"
else
    logged scaffold npm exec --yes --package="${generators[0]}" -- create-serpens "$app" \
        --template "$template" --framework-wheel "${wheels[0]}" --npm-cli "${cli_archives[0]}" --npm-api "${api_archives[0]}"
fi

cd "$app"
(
    cd src-serpens
    test ! -e .venv
    test ! -e uv.lock
    logged venv uv venv --python /usr/bin/python3 --system-site-packages
    logged uv-sync uv sync --python /usr/bin/python3
)

if [[ "$template" == vanilla ]]; then
    cd src-serpens
    driver=(uv run --no-sync python -m serpens)
else
    logged npm-install npm install --no-audit --no-fund
    # Require the bundled TypeScript API to complete IPC before the starter renders.
    entry=src/main.ts
    if [[ "$template" == react ]]; then entry=src/main.tsx; fi
    cat > src/serpens-acceptance.ts <<'TS'
import { invoke, isSerpens } from "@serpens-app/api/core";
import { appDataDir } from "@serpens-app/api/path";

if (!isSerpens()) throw new Error("Missing desktop bridge");
const result = await invoke<{ message: string }>("app.ping", {scope: "desktop", name: "API"});
if (result.message !== "Hello, API!") throw new Error("Incorrect typed reply");
const denied = await appDataDir().catch((error: Error) => error.message);
if (denied !== "PERMISSION_DENIED") throw new Error("Unexpected directory permission");
TS
    sed -i '1i import "./serpens-acceptance";' "$entry"
    driver=(npm run serpens --)
fi

logged plugin-install "${driver[@]}" plugin add "${plugins[0]}"

logged dev bash "$archives/run-ubuntu-desktop.sh" "$desktop" \
    timeout 180s "${driver[@]}" dev --verify --mode "$mode"
jq -nR '
    [inputs | fromjson? | select(type == "object" and has("checks"))]
    | if length == 1 then .[0] else error("Expected one development verification report") end
' "$reports/dev.log" > "$reports/dev.json"
check_roundtrip "$reports/dev.json"

logged build "${driver[@]}" build --mode "$mode"
packages=(.artifacts/dist/"$app"-*-"$mode"-amd64.deb)
if (( ${#packages[@]} != 1 )); then
    echo "Expected one generated Ubuntu package for $app in $mode." >&2
    exit 1
fi
package="$reports/${packages[0]##*/}"
cp -- "${packages[0]}" "$package"
(cd "$reports" && sha256sum -- "${package##*/}" > package.sha256)
test "$(dpkg-deb --field "$package" Package)" = "$app"
logged install sudo apt-get install -y --no-install-recommends "$package"
test -r "/opt/$app/app/sdk/serpens.png"
grep -Fx "Icon=/opt/$app/app/sdk/serpens.png" "/usr/share/applications/$app.desktop"

smoke_home="$work/Installed app données"
mkdir "$smoke_home"
cd "$smoke_home"
logged installed sudo unshare --net -- runuser -u "$(id -un)" -- env -i \
    PATH=/usr/bin:/bin LANG=C.UTF-8 HOME="$smoke_home" \
    bash "$archives/run-ubuntu-desktop.sh" "$desktop" \
    timeout 90s "/usr/bin/$app" --verify --report "$reports/installed.json"
check_roundtrip "$reports/installed.json"
manifest=$(sha256sum "/opt/$app/manifest.json")
jq -e --arg mode "$mode" --arg prefix "/opt/$app/runtime" --arg manifest "${manifest%% *}" '
    .status == "passed" and .host == "linux" and .mode == $mode and
    .prefix == $prefix and .python == ($prefix + "/bin/python3") and .manifest_sha256 == $manifest and
    (.plugins | any(.id == "notes" and .distribution == "serpens-notes")) and
    (.windows.main | keys | all(startswith("notes:") | not))
' "$reports/installed.json"
