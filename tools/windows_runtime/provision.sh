#!/bin/bash
# Inside the new root only. No package is downloaded during provisioning.
set -euo pipefail
test -d /build-input/deb
test ! -e /opt/diffeoforge
export DEBIAN_FRONTEND=noninteractive
dpkg --install /build-input/deb/*.deb
dpkg --audit
ldconfig
df=/opt/diffeoforge/reference
/usr/local/bin/python3.8 -m venv "$df"
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INDEX=1 PIP_NO_CACHE_DIR=1
export PIP_FIND_LINKS=/build-input/downloads PIP_NO_BUILD_ISOLATION=1
for lock in bootstrap cpu; do
    "$df/bin/python" -m pip install --no-build-isolation --no-compile --require-hashes \
        -r "/build-input/$lock.lock"
done
"$df/bin/python" -m pip check
"$df/bin/python" -m pip list --format=json > "$df/python-packages.json"
dpkg-query -W -f='${Package}\t${Version}\n' > "$df/debian-packages.tsv"
install -m 0644 /build-input/DEFORMETRICA-LICENSE.txt "$df/DEFORMETRICA-LICENSE.txt"
install -m 0755 /build-input/df-check "$df/bin/df-check"
ln -s "$df/bin/cmake" /usr/local/bin/cmake
groupadd --gid 1000 df
useradd --uid 1000 -g df --shell /bin/bash --create-home --no-log-init df
cat > /etc/wsl.conf <<'WSL'
[user]
default=df
[interop]
enabled=false
appendWindowsPath=false
[automount]
enabled=true
root=/mnt/
WSL
printf 'DiffeoForge-Reference-4.3/4.3.0/1\n' > "$df/.diffeoforge-runtime"
