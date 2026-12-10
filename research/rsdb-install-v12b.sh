#!/usr/bin/env bash
# Install exact V12b over exact V12a, preserve an independent rollback.
set -Eeuo pipefail
KVER=7.3.6-300.fc45.x86_64
UPSTREAM=7556552a9c4188f774b517f9da2e75dfd4abb803
TARGET="/usr/lib/modules/$KVER/updates/kait2en-wireless"
BACKUP="/var/lib/kait2en-rsdb-diagnostics/$KVER"
SNAP="$BACKUP/v12a-before-v12b"
PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
modules=(brcmutil brcmfmac brcmfmac-wcc brcmfmac-cyw brcmfmac-bca)
die() { echo "STOP: $*" >&2; exit 1; }
[[ $EUID = 0 ]] || die "Run as root"
restore_v12a() {
    (cd "$SNAP" && sha256sum -c SHA256SUMS) || return 1
    local m
    for m in "${modules[@]}"; do
        [[ -f "$SNAP/$m.ko.xz" ]] || return 1
        install -m644 "$SNAP/$m.ko.xz" "$TARGET/$m.ko.xz" || return 1
    done
    (umask 022; depmod -a "$KVER") || return 1
    (umask 022; dracut --force "/boot/initramfs-$KVER.img" "$KVER") || return 1
}
verify_artifact() {
    local dir="$1" rev="$2"
    (cd "$dir" && sha256sum -c SHA256SUMS)
    grep -Fxq "kernel=$KVER" "$dir/build-info.txt" || die "Kernel mismatch"
    grep -Fxq "upstream=$UPSTREAM" "$dir/build-info.txt" || die "Upstream mismatch"
    grep -Fxq "revision=$rev" "$dir/build-info.txt" || die "Revision mismatch: expected $rev"
}
case "${1:-}" in
install)
    [[ $(uname -r) = "$KVER" && $# = 2 && -d "$2" ]] || die "Use install /path/to/extracted-v12a on $KVER"
    DIR="$(cd "$(dirname "$0")" && pwd)"
    PREV="$(cd "$2" && pwd)"
    verify_artifact "$PREV" 12a
    verify_artifact "$DIR" 12b
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -f "$BACKUP/rollback.sh" && -f "$BACKUP/v11a-before-v12a/rollback.sh" ]] || die "Previous rollback missing"
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    (cd "$BACKUP/v11a-before-v12a" && sha256sum -c SHA256SUMS)
    [[ ! -e "$SNAP" ]] || die "V12a snapshot already exists; refusing overwrite"
    for pair in kai_rsdb_mode:-2 kai_rsdb_probe:N kai_apsta:Y kai_apsta_restore:Y kai_bss_start:0 kai_bss_stop:Y kai_rsdb_down:N kai_disable_inband_ds:N kai_ap_wlc_index:1 kai_ap_ifname_policy:Y kai_scan_trace:Y; do
        param="${pair%%:*}"
        [[ "$(cat "/sys/module/brcmfmac/parameters/$param")" = "${pair#*:}" ]] || die "Unexpected V12a baseline parameter: $param"
    done
    for m in "${modules[@]}"; do
        cmp -s "$PREV/modules/$m.ko.xz" "$TARGET/$m.ko.xz" || die "Installed module differs from V12a: $m"
        [[ "$(modinfo -F vermagic "$TARGET/$m.ko.xz")" = "$KVER "* ]] || die "Installed module mismatch: $m"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]] || die "New module mismatch: $m"
    done
    modinfo -p "$DIR/modules/brcmfmac.ko.xz" | grep '^kai_ap_teardown_guard:'
    modinfo -p "$DIR/modules/brcmfmac.ko.xz" | grep '^kai_scan_trace:'
    mkdir -m700 "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS && sha256sum -c SHA256SUMS)
    install -m700 "$0" "$SNAP/rollback.sh"
    trap 'rc=$?; trap - ERR; echo "Installation failed; restoring V12a" >&2; restore_v12a || echo "Restore failed; use fallback kernel and saved rollback" >&2; exit "$rc"' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        cmp "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    (umask 022; depmod -a "$KVER")
    (umask 022; dracut --force "/boot/initramfs-$KVER.img" "$KVER")
    trap - ERR
    echo "V12b installed; new teardown guard defaults off. Reboot normally."
    echo "Rollback: sudo $SNAP/rollback.sh rollback"
    ;;
rollback)
    restore_v12a || die "Restore failed; use fallback kernel or original offline rollback"
    grubby --update-kernel="/boot/vmlinuz-$KVER" --remove-args="brcmfmac.kai_ap_teardown_guard"
    echo "V12a restored. Reboot."
    ;;
*) die "Usage: $0 install /path/to/extracted-v12a | rollback";;
esac
