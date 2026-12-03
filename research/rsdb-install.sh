#!/usr/bin/env bash
set -Eeuo pipefail
KVER=7.3.6-300.fc45.x86_64
[[ $EUID = 0 && $(uname -r) = "$KVER" ]] || { echo "Run as root on $KVER"; exit 1; }
DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="/usr/lib/modules/$KVER/updates/kait2en-wireless"
BACKUP="/var/lib/kait2en-rsdb-diagnostics/$KVER"
modules=(brcmutil brcmfmac brcmfmac-wcc brcmfmac-cyw brcmfmac-bca)
restore_from() {
    local source="$1"
    for m in "${modules[@]}"; do
        [[ -f "$source/$m.ko.xz" ]] || return 1
    done
    for m in "${modules[@]}"; do
        install -m644 "$source/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
}
restore() { restore_from "$BACKUP"; }
case "${1:-}" in
install)
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ ! -e "$BACKUP" ]] || { echo "Backup already exists; rollback first"; exit 1; }
    for m in "${modules[@]}"; do
        [[ -f "$TARGET/$m.ko.xz" && -f "$DIR/modules/$m.ko.xz" ]]
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]]
    done
    mkdir -p "$BACKUP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$BACKUP/"
    done
    (cd "$BACKUP" && sha256sum *.ko.xz > SHA256SUMS)
    install -m755 "$DIR/rsdb-install.sh" "$BACKUP/rollback.sh"
    trap 'echo "Installation failed; attempting restoration" >&2; restore || echo "Manual rollback required" >&2' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "Installed. Reboot with Ethernet available. Offline rollback: sudo $BACKUP/rollback.sh rollback"
    ;;
upgrade-v3)
    # Never overwrite the original offline rollback. Require an exact v3 input.
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -n "${2:-}" && -d "$2/modules" ]]
    PREV="$(cd "$2" && pwd)"
    (cd "$PREV" && sha256sum -c SHA256SUMS)
    grep -Fxq "revision=3" "$PREV/build-info.txt"
    [[ -f "$BACKUP/rollback.sh" ]]
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    SNAP="$BACKUP/v3-before-v4"
    [[ ! -e "$SNAP" ]] || { echo "v3 snapshot already exists; refusing overwrite"; exit 1; }
    for m in "${modules[@]}"; do
        cmp -s "$PREV/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]]
    done
    mkdir "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS)
    trap 'echo "Upgrade failed; restoring v3" >&2; restore_from "$SNAP" || echo "Use original offline rollback" >&2' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "v4 installed; reboot with fallback available. Original backup preserved at $BACKUP."
    ;;
upgrade-v4)
    # Never overwrite the original offline rollback. Require an exact v4 input.
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -n "${2:-}" && -d "$2/modules" ]]
    PREV="$(cd "$2" && pwd)"
    (cd "$PREV" && sha256sum -c SHA256SUMS)
    grep -Fxq "revision=4" "$PREV/build-info.txt"
    [[ -f "$BACKUP/rollback.sh" ]]
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    SNAP="$BACKUP/v4-before-v5"
    [[ ! -e "$SNAP" ]] || { echo "v4 snapshot already exists; refusing overwrite"; exit 1; }
    for m in "${modules[@]}"; do
        cmp -s "$PREV/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]]
    done
    mkdir "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS)
    trap 'echo "Upgrade failed; restoring v4" >&2; restore_from "$SNAP" || echo "Use original offline rollback" >&2' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "v5 installed; reboot with fallback available. Original backup preserved at $BACKUP."
    ;;
upgrade-v5)
    # Never overwrite the original offline rollback. Require an exact v5 input.
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -n "${2:-}" && -d "$2/modules" ]]
    PREV="$(cd "$2" && pwd)"
    (cd "$PREV" && sha256sum -c SHA256SUMS)
    grep -Fxq "revision=5" "$PREV/build-info.txt"
    [[ -f "$BACKUP/rollback.sh" ]]
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    SNAP="$BACKUP/v5-before-v6"
    [[ ! -e "$SNAP" ]] || { echo "v5 snapshot already exists; refusing overwrite"; exit 1; }
    for m in "${modules[@]}"; do
        cmp -s "$PREV/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]]
    done
    mkdir "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS)
    trap 'echo "Upgrade failed; restoring v5" >&2; restore_from "$SNAP" || echo "Use original offline rollback" >&2' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "v6 installed; reboot with fallback available. Original backup preserved at $BACKUP."
    ;;
upgrade-v6)
    # Never overwrite the original offline rollback. Require an exact v6 input.
    (cd "$DIR" && sha256sum -c SHA256SUMS)
    PATCHDIR=/usr/local/libexec/kait2en/wireless/patches
    (cd "$PATCHDIR" && sha256sum -- *.patch | cut -d " " -f 1) | diff -u "$DIR/installed-patch-hashes.txt" -
    [[ -n "${2:-}" && -d "$2/modules" ]]
    PREV="$(cd "$2" && pwd)"
    (cd "$PREV" && sha256sum -c SHA256SUMS)
    grep -Fxq "revision=6" "$PREV/build-info.txt"
    [[ -f "$BACKUP/rollback.sh" ]]
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    SNAP="$BACKUP/v6-before-v7"
    [[ ! -e "$SNAP" ]] || { echo "v6 snapshot already exists; refusing overwrite"; exit 1; }
    for m in "${modules[@]}"; do
        cmp -s "$PREV/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
        [[ "$(modinfo -F vermagic "$DIR/modules/$m.ko.xz")" = "$KVER "* ]]
    done
    mkdir "$SNAP"
    for m in "${modules[@]}"; do
        cp -p "$TARGET/$m.ko.xz" "$SNAP/"
    done
    (cd "$SNAP" && sha256sum *.ko.xz > SHA256SUMS)
    trap 'echo "Upgrade failed; restoring v6" >&2; restore_from "$SNAP" || echo "Use original offline rollback" >&2' ERR
    for m in "${modules[@]}"; do
        install -m644 "$DIR/modules/$m.ko.xz" "$TARGET/$m.ko.xz"
    done
    depmod -a "$KVER"
    dracut --force "/boot/initramfs-$KVER.img" "$KVER"
    trap - ERR
    echo "v7 installed; reboot with fallback available. Original backup preserved at $BACKUP."
    ;;
rollback-v2)
    SNAP="$BACKUP/v2-before-v3"
    (cd "$SNAP" && sha256sum -c SHA256SUMS)
    restore_from "$SNAP"
    echo "v2 restored. Reboot."
    ;;
rollback-v3)
    SNAP="$BACKUP/v3-before-v4"
    (cd "$SNAP" && sha256sum -c SHA256SUMS)
    restore_from "$SNAP"
    echo "v3 restored. Reboot."
    ;;
rollback-v4)
    SNAP="$BACKUP/v4-before-v5"
    (cd "$SNAP" && sha256sum -c SHA256SUMS)
    restore_from "$SNAP"
    echo "v4 restored. Reboot."
    ;;
rollback-v5)
    SNAP="$BACKUP/v5-before-v6"
    (cd "$SNAP" && sha256sum -c SHA256SUMS)
    restore_from "$SNAP"
    echo "v5 restored. Reboot."
    ;;
rollback-v6)
    SNAP="$BACKUP/v6-before-v7"
    (cd "$SNAP" && sha256sum -c SHA256SUMS)
    restore_from "$SNAP"
    echo "v6 restored. Reboot."
    ;;
rollback)
    (cd "$BACKUP" && sha256sum -c SHA256SUMS)
    restore
    echo "Original modules restored. Reboot. Backup retained at $BACKUP."
    ;;
*) echo "Usage: $0 install|upgrade-v3 /path/to/v3|upgrade-v4 /path/to/v4|upgrade-v5 /path/to/v5|rollback-v5|upgrade-v6 /path/to/v6|rollback-v6|rollback-v2|rollback-v3|rollback-v4|rollback"; exit 2;;
esac
