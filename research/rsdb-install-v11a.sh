#!/usr/bin/env bash
# Upgrade exact V10 to V11a while preserving all previous recovery snapshots.
set -Eeuo pipefail
KVER=7.3.6-300.fc45.x86_64
UPSTREAM=7556552a9c4188f774b517f9da2e75dfd4abb803
TARGET="/usr/lib/modules/$KVER/updates/kait2en-wireless"
BACKUP="/var/lib/kait2en-rsdb-diagnostics/$KVER"
SNAP="$BACKUP/v10-before-v11a"
PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
modules=(brcmutil brcmfmac brcmfmac-wcc brcmfmac-cyw brcmfmac-bca)
die() { echo "STOP: $*" >&2; exit 1; }
[[ $EUID = 0 && $(uname -r) = "$KVER" ]] || die "Run as root on $KVER"
restore_v10() {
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
    [[ $# = 2 && -d "$2" ]] || die "Pass the extracted V10 artifact directory"
    DIR="$(cd "$(dirname "$0")" && pwd)"
    PREV="$(cd "$2" && pwd)"
    (cd "$PREV" && sha256sum -c SHA256SUMS)
    grep -Fxq "revision=10" "$PREV/build-info.txt" || die "Not V10 baseline"
    grep -Fxq "kernel=$KVER" "$PREV/build-info.txt" || die "V10 kernel mismatch"
    grep -Fxq "upstream=$UPSTREAM" "$PREV/build-info.txt" || die "V10 upstream mismatch"
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    grep -Fxq "kernel=$KVER" "$DIR/build-info.txt" || die "Kernel mismatch"
    grep -Fxq "upstream=$UPSTREAM" "$DIR/build-info.txt" || die "Upstream mismatch"
    grep -Fxq 'revision=11a' "$DIR/build-info.txt" || die "Not V11a"
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -f "$BACKUP/rollback.sh" ]] || die "Original rollback missing"
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    [[ ! -e "$SNAP" ]] || die "V10 snapshot already exists; refusing overwrite"
    [[ -d /sys/module/brcmfmac/parameters ]] || die "Driver not loaded"
    for pair in kai_rsdb_mode:-2 kai_rsdb_probe:N kai_apsta:Y kai_bss_start:0 kai_bss_stop:Y kai_rsdb_down:N kai_disable_inband_ds:N kai_ap_wlc_index:-1; do
        param="${pair%%:*}"
        [[ "$(cat "/sys/module/brcmfmac/parameters/$param")" = "${pair#*:}" ]] || die "Use validated V10 primary-AP flags before installing V11a: $param"
    done
    [[ -f "$BACKUP/kait2en-updated-before-v7/rollback.sh" ]] || die "Updated baseline rollback missing"
    (cd "$BACKUP/kait2en-updated-before-v7" && sha256sum -c SHA256SUMS)
    [[ -f "$BACKUP/v7-before-v8/rollback.sh" ]] || die "V7 rollback missing"
    (cd "$BACKUP/v7-before-v8" && sha256sum -c SHA256SUMS)
    [[ -f "$BACKUP/v8-before-v9/rollback.sh" ]] || die "V8 rollback missing"
    (cd "$BACKUP/v8-before-v9" && sha256sum -c SHA256SUMS)
    [[ -f "$BACKUP/v9-before-v10/rollback.sh" ]] || die "V9 rollback missing"
    (cd "$BACKUP/v9-before-v10" && sha256sum -c SHA256SUMS)
    for m in "${modules[@]}"; do
        [[ -f "$TARGET/$m.ko.xz" && -f "$DIR/modules/$m.ko.xz" ]] || die "Missing module $m"
        cmp -s "$PREV/modules/$m.ko.xz" "$TARGET/$m.ko.xz" || die "Installed module differs from V10: $m"
        [[ "$(modinfo -F vermagic "$TARGET/$m.ko.xz")" = "$KVER "* ]] || die "Current module mismatch: $m"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]] || die "Artifact module mismatch: $m"
    done
    modinfo -p "$DIR/modules/brcmfmac.ko.xz" | grep '^kai_apsta_restore:'
    mkdir -m700 "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS && sha256sum -c SHA256SUMS)
    install -m700 "$0" "$SNAP/rollback.sh"
    trap 'rc=$?; trap - ERR; echo "Installation failed; restoring V10" >&2; restore_v10 || echo "Automatic restoration failed; use offline rollback or fallback kernel" >&2; exit "$rc"' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        cmp "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "V11a installed. Reboot normally. Offline rollback: sudo $SNAP/rollback.sh rollback"
    ;;
rollback)
    restore_v10 || die "Restore failed; use fallback kernel or original offline rollback"
    grubby --update-kernel="/boot/vmlinuz-$KVER" --remove-args="brcmfmac.kai_apsta_restore"
    echo "V10 restored. Reboot."
    ;;
*) die "Usage: $0 install /path/to/v10 | rollback";;
esac
