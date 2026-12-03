#!/usr/bin/env bash
# Install the already-built V7 artifact after a KaiT2en update replaced V6.
set -Eeuo pipefail
KVER=7.3.6-300.fc45.x86_64
UPSTREAM=7556552a9c4188f774b517f9da2e75dfd4abb803
TARGET="/usr/lib/modules/$KVER/updates/kait2en-wireless"
BACKUP="/var/lib/kait2en-rsdb-diagnostics/$KVER"
SNAP="$BACKUP/kait2en-updated-before-v7"
PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
modules=(brcmutil brcmfmac brcmfmac-wcc brcmfmac-cyw brcmfmac-bca)
die() { echo "STOP: $*" >&2; exit 1; }
[[ $EUID = 0 && $(uname -r) = "$KVER" ]] || die "Run as root on $KVER"
restore_updated() {
    (cd "$SNAP" && sha256sum -c SHA256SUMS) || return 1
    local m
    for m in "${modules[@]}"; do
        [[ -f "$SNAP/$m.ko.xz" ]] || return 1
        install -m644 "$SNAP/$m.ko.xz" "$TARGET/$m.ko.xz" || return 1
    done
    depmod -a "$KVER" || return 1
    dracut --force "/boot/initramfs-$KVER.img" "$KVER" || return 1
}
case "${1:-}" in
install)
    [[ $# = 2 && -d "$2" ]] || die "Pass the extracted V7 artifact directory"
    DIR="$(cd "$2" && pwd)"
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    grep -Fxq "kernel=$KVER" "$DIR/build-info.txt" || die "Kernel mismatch"
    grep -Fxq "upstream=$UPSTREAM" "$DIR/build-info.txt" || die "Upstream mismatch"
    grep -Fxq 'revision=7' "$DIR/build-info.txt" || die "Not V7"
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -f "$BACKUP/rollback.sh" ]] || die "Original rollback missing"
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    [[ ! -e "$SNAP" ]] || die "Updated baseline snapshot already exists; refusing overwrite"
    [[ -d /sys/module/brcmfmac/parameters ]] || die "Driver not loaded"
    if compgen -G '/sys/module/brcmfmac/parameters/kai_*' >/dev/null; then
        die "Loaded driver is experimental"
    fi
    if modinfo -p "$TARGET/brcmfmac.ko.xz" | grep -E '^kai_' ; then
        die "On-disk driver is experimental"
    fi
    for m in "${modules[@]}"; do
        [[ -f "$TARGET/$m.ko.xz" && -f "$DIR/modules/$m.ko.xz" ]] || die "Missing module $m"
        [[ "$(modinfo -F vermagic "$TARGET/$m.ko.xz")" = "$KVER "* ]] || die "Current module mismatch: $m"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]] || die "Artifact module mismatch: $m"
    done
    modinfo -p "$DIR/modules/brcmfmac.ko.xz" | grep '^kai_rsdb_mode:'
    mkdir -m700 "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS && sha256sum -c SHA256SUMS)
    install -m700 "$0" "$SNAP/rollback.sh"
    trap 'rc=$?; trap - ERR; echo "Installation failed; restoring updated baseline" >&2; restore_updated || echo "Automatic restoration failed; use offline rollback or fallback kernel" >&2; exit "$rc"' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        cmp "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "V7 installed. Reboot normally. Offline rollback: sudo $SNAP/rollback.sh rollback"
    ;;
rollback)
    restore_updated || die "Restore failed; use fallback kernel or original offline rollback"
    echo "Updated KaiT2en baseline restored. Reboot."
    ;;
*) die "Usage: $0 install /path/to/v7 | rollback";;
esac
