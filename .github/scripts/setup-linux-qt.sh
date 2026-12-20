#!/usr/bin/env bash
set -euo pipefail

sudo apt-get update
sudo apt-get install -y --no-install-recommends libcairo2-dev pkg-config libegl1 libopengl0 libpulse0 \
    libva-drm2 libva-x11-2 pipewire-bin libpipewire-0.3-common

# The offscreen Qt platform still connects to PipeWire on multimedia startup.
# Give this job a private socket, independent of any desktop session.
PIPEWIRE_RUNTIME_DIR=$(mktemp -d "$RUNNER_TEMP/pipewire.XXXXXXXX")
export PIPEWIRE_RUNTIME_DIR
log="$PIPEWIRE_RUNTIME_DIR/pipewire.log"
pipewire </dev/null >"$log" 2>&1 &
pid=$!
for _ in {1..50}; do
    if [[ -S "$PIPEWIRE_RUNTIME_DIR/pipewire-0" ]]; then
        echo "PIPEWIRE_RUNTIME_DIR=$PIPEWIRE_RUNTIME_DIR" >> "$GITHUB_ENV"
        exit 0
    fi
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.1
done
cat "$log" >&2
exit 1
