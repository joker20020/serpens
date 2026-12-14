#!/usr/bin/env bash
set -euo pipefail

log=${1:?Pass a log path, followed by the command to run.}
shift
mkdir -p -- "$(dirname -- "$log")"
marker=$(openssl rand -hex 16)

# Test output can contain text that resembles GitHub workflow commands.
printf '::stop-commands::%s\n' "$marker"
if "$@" 2>&1 | tee "$log"; then
    status=0
else
    status=$?
fi
printf '::%s::\n' "$marker"

if (( status != 0 )); then
    /usr/bin/python3 - "$log" "$status" <<'PY'
import re
import sys
from pathlib import Path

log = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
findings = [f"Process exited with status {sys.argv[2]}."]
if re.search(r"bwrap:[^\n]*(?:namespace|uid map|permission denied|operation not permitted)", log, re.I):
    findings.append("Bubblewrap could not create its sandbox namespaces.")
if "Failed to fully launch dbus-proxy" in log:
    findings.append("WebKitGTK could not launch its D-Bus proxy.")
if "GTK could not open a Wayland or X11 display" in log or "Weston did not create a Wayland socket" in log:
    findings.append("The native display could not be opened.")
if "Timed out waiting for document handshake" in log:
    findings.append("The WebView document handshake timed out.")
failures = re.findall(r"^(?:ERROR|FAILED) (tests/(?:e2e|platforms|macos)/\w+\.py::\w+)\b", log, re.MULTILINE)
if failures:
    findings.append("Failing cases: " + ", ".join(dict.fromkeys(failures)) + ".")
locations = re.findall(r"(?:src/)?serpens/([\w/]+\.py:\d+): ([\w.]+(?:Error|Exception))\b", log)
if locations:
    findings.append("Source: " + ", ".join(dict.fromkeys(f"{path} {kind}" for path, kind in locations)) + ".")
checks = re.findall(r"^(tests/(?:platforms|macos|e2e)/\w+\.py:\d+): (\w+)", log, re.MULTILINE)
if checks:
    findings.append("Assertions: " + ", ".join(dict.fromkeys(f"{path} {kind}" for path, kind in checks)) + ".")
message = " ".join(findings).replace("%", "%25")
print(f"::error title=Desktop acceptance::{message} See the job log for details.")
PY
fi
exit "$status"
