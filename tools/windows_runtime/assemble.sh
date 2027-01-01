#!/bin/bash
# Linux x86-64 build host. Run in a private, fresh work directory as root.
set -euo pipefail
umask 022
test "$(id -u)" = 0 && test "$(uname -m)" = x86_64 || exit 2
test "$#" = 2 || { echo "usage: $0 DOWNLOAD_DIR NEW_WORK_DIR" >&2; exit 2; }
src=$(realpath "$(dirname "$0")")
cache=$(realpath "$1")
mkdir -m 700 -- "$2"
work=$(realpath "$2")
python3 -IB "$src/prepare_inputs.py" "$cache" "$work"
cd "$work"
unshare --mount --pid --fork --net --propagation private /bin/bash -eu <<'PROVISION'
mount -t proc proc root/proc
mount -t tmpfs tmpfs root/dev
for file in null zero random urandom; do
    touch "root/dev/$file"
    mount --bind "/dev/$file" "root/dev/$file"
done
mkdir root/dev/shm
chmod 1777 root/dev/shm
mount -t tmpfs tmpfs root/tmp
mount --bind inputs root/build-input
mount -o remount,bind,ro root/build-input
env -i HOME=/root PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 \
    /usr/sbin/chroot root /bin/bash /build-input/provision.sh
PROVISION
rmdir root/build-input
# The default WSL user is unprivileged. Test in an isolated namespace before archiving.
bash "$src/check-root.sh" "$work/root"
tar --sort=name --numeric-owner --mtime='@0' -cf - -C root . | gzip -n -2 > reference.tar.gz
sha256sum reference.tar.gz > reference.tar.gz.sha256
cat reference.tar.gz.sha256
