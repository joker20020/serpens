#!/usr/bin/env bash
set -euo pipefail

desktop=${1:?Pass wayland or x11, followed by the command to run.}
shift
export XDG_SESSION_TYPE="$desktop" GDK_BACKEND="$desktop"
export GSK_RENDERER=cairo LIBGL_ALWAYS_SOFTWARE=1

case "$desktop" in
    x11)
        unset WAYLAND_DISPLAY WAYLAND_SOCKET
        # A desktop session provides this for WebKit's D-Bus proxy socket.
        # Keep the pathname short even when an offline test overrides HOME.
        runtime_dir=$(mktemp -d /tmp/serpens-x11.XXXXXX)
        export XDG_RUNTIME_DIR="$runtime_dir"
        trap 'rm -rf -- "$runtime_dir"' EXIT
        dbus-run-session -- xvfb-run --auto-servernum \
            --server-args="-screen 0 1280x800x24 -nolisten tcp" "$@"
        ;;
    wayland)
        unset DISPLAY WAYLAND_SOCKET
        runtime_dir=$(mktemp -d)
        export XDG_RUNTIME_DIR="$runtime_dir" WAYLAND_DISPLAY=serpens-wayland
        weston --backend=headless --renderer=pixman --width=1280 --height=800 \
            --socket="$WAYLAND_DISPLAY" --no-config >"$runtime_dir/weston.log" 2>&1 &
        weston_pid=$!
        cleanup() {
            kill "$weston_pid" 2>/dev/null || true
            wait "$weston_pid" 2>/dev/null || true
            cat "$runtime_dir/weston.log"
            rm -rf -- "$runtime_dir"
        }
        trap cleanup EXIT
        for _ in {1..100}; do
            if [[ -S "$runtime_dir/$WAYLAND_DISPLAY" ]]; then
                dbus-run-session -- "$@"
                exit
            fi
            kill -0 "$weston_pid" 2>/dev/null || break
            sleep 0.1
        done
        echo "Weston did not create a Wayland socket." >&2
        exit 1
        ;;
    *)
        echo "Expected wayland or x11." >&2
        exit 2
        ;;
esac
