#!/bin/bash
set -euo pipefail
root=$(realpath "$1")
test "$(cat "$root/opt/diffeoforge/reference/.diffeoforge-runtime")" = DiffeoForge-Reference-4.3/4.3.0/1
cd "$root"
unshare --mount --pid --fork --net --propagation private /bin/bash -eu <<'CHECK'
mount -t proc proc proc
mount -t tmpfs tmpfs dev
for file in null zero random urandom; do
    touch "dev/$file"
    mount --bind "/dev/$file" "dev/$file"
done
mkdir dev/shm
chmod 1777 dev/shm
mount -t tmpfs tmpfs tmp
mount -t tmpfs -o uid=1000,gid=1000 tmpfs home/df
env -i HOME=/home/df USER=df PATH=/usr/local/bin:/usr/bin:/bin LC_ALL=C.UTF-8 \
    /usr/sbin/chroot --userspec=1000:1000 . /bin/bash -eu -o pipefail -c '
cd /home/df
/usr/bin/python3 -I -B -c "import pathlib, signal, subprocess"
/opt/diffeoforge/reference/bin/deformetrica --help | grep -Fx "version 4.3.0"
/opt/diffeoforge/reference/bin/df-check | grep -Fx "DF_REFERENCE_CPU_OK"'
CHECK
