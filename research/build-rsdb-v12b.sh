#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KVER=7.3.6-300.fc45.x86_64
VER=7.3.6
REL=300.fc45
UPSTREAM=7556552a9c4188f774b517f9da2e75dfd4abb803
KOJI="https://kojipkgs.fedoraproject.org/packages/kernel/$VER/$REL"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
OUT="$ROOT/out"
mkdir -p "$OUT/modules" "$W/srpm" "$W/unpacked"
dnf5 -y install gcc make git-core patch cpio curl elfutils-libelf-devel \
    openssl-devel flex bison bc perl python3 tar xz kmod binutils rpm-build dwarves
curl --fail --retry 3 -L "$KOJI/x86_64/kernel-devel-$KVER.rpm" -o "$W/devel.rpm"
dnf5 -y install "$W/devel.rpm"
curl --fail --retry 3 -L "$KOJI/src/kernel-$VER-$REL.src.rpm" -o "$W/source.rpm"
(cd "$W/srpm" && rpm2cpio "$W/source.rpm" | cpio -idm --quiet)
tarball=$(find "$W/srpm" -maxdepth 1 -name 'linux-*.tar.xz' -print -quit)
redhat=$(find "$W/srpm" -maxdepth 1 -name 'patch-*-redhat.patch' -print -quit)
[[ -f "$tarball" && -f "$redhat" ]]
tar -xf "$tarball" -C "$W/unpacked"
tree=$(find "$W/unpacked" -mindepth 1 -maxdepth 1 -type d -print -quit)
git -C "$tree" apply "$redhat"
git init "$W/upstream"
git -C "$W/upstream" fetch --depth=1 https://github.com/kaiT2en/KaiT2en-Fedora.git "$UPSTREAM"
git -C "$W/upstream" checkout --detach FETCH_HEAD
patchdir="$W/upstream/patches/runtime/wireless"
mapfile -t patches < <(grep -vE '^$|^#' "$patchdir/series")
mapfile -t hashes < "$ROOT/research/installed-patch-hashes.txt"
[[ "${#patches[@]}" = 27 && "${#hashes[@]}" = 27 ]]
for i in "${!patches[@]}"; do
    p="${patches[i]}"
    [[ "$p" =~ ^[0-9]{4}-[A-Za-z0-9._-]+\.patch$ ]]
    [[ "$p" == "$(printf '%04d' "$((i+1))")-"* ]]
    printf '%s  %s\n' "${hashes[i]}" "$patchdir/$p" | sha256sum -c -
    if patch -d "$tree" -p1 --dry-run --batch --forward --fuzz=3 --no-backup-if-mismatch < "$patchdir/$p" >/dev/null; then
        patch -d "$tree" -p1 --batch --forward --fuzz=3 --no-backup-if-mismatch < "$patchdir/$p"
    elif patch -d "$tree" -p1 --dry-run --batch --reverse --fuzz=3 --no-backup-if-mismatch < "$patchdir/$p" >/dev/null; then
        echo "Already present: $p"
    else
        echo "Patch mismatch: $p" >&2; exit 1
    fi
done
broad="$tree/drivers/net/wireless/broadcom/brcm80211"
cp "$broad/brcmfmac/fwil.c" "$W/fwil.original"
cp "$broad/brcmfmac/cfg80211.c" "$W/cfg80211.original"
cp "$broad/brcmfmac/cfg80211.h" "$W/cfg80211-h.original"
cp "$broad/brcmfmac/common.c" "$W/common.original"
cp "$broad/brcmfmac/common.h" "$W/common-h.original"
cp "$broad/brcmfmac/msgbuf.c" "$W/msgbuf.original"
cp "$broad/brcmfmac/pcie.c" "$W/pcie.original"
python3 -m py_compile "$ROOT/research/instrument-rsdb-v12b.py"
bash -n "$ROOT/research/rsdb-install-v12b.sh"
python3 "$ROOT/research/instrument-rsdb-v12b.py" "$broad/brcmfmac"
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/fwil.c "$W/fwil.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/fwil.c "$broad/brcmfmac/fwil.c" \
    > "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c "$W/cfg80211.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c "$broad/brcmfmac/cfg80211.c" \
    >> "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/common.c "$W/common.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/common.c "$broad/brcmfmac/common.c" \
    >> "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/common.h "$W/common-h.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/common.h "$broad/brcmfmac/common.h" \
    >> "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/msgbuf.c "$W/msgbuf.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/msgbuf.c "$broad/brcmfmac/msgbuf.c" \
    >> "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/pcie.c "$W/pcie.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/pcie.c "$broad/brcmfmac/pcie.c" \
    >> "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.h "$W/cfg80211-h.original" \
    --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.h "$broad/brcmfmac/cfg80211.h" \
    >> "$OUT/rsdb-diagnostics.patch" || [[ $? = 1 ]]
headers="/usr/src/kernels/$KVER"
[[ -r "$headers/.config" ]]
make -j"$(nproc)" -C "$headers" M="$broad/brcmutil" CONFIG_BRCMDBG=y 'KCPPFLAGS=-DDEBUG -DCONFIG_BRCMDBG=1' modules
make -j"$(nproc)" -C "$headers" M="$broad/brcmfmac" \
    KBUILD_EXTRA_SYMBOLS="$broad/brcmutil/Module.symvers" CONFIG_BRCMDBG=y 'KCPPFLAGS=-DDEBUG -DCONFIG_BRCMDBG=1' modules
for mod in brcmutil/brcmutil.ko brcmfmac/brcmfmac.ko brcmfmac/wcc/brcmfmac-wcc.ko brcmfmac/cyw/brcmfmac-cyw.ko brcmfmac/bca/brcmfmac-bca.ko; do
    [[ "$(modinfo -F vermagic "$broad/$mod")" == "$KVER "* ]]
    install -m644 "$broad/$mod" "$OUT/modules/"
    strip --strip-debug "$OUT/modules/${mod##*/}"
    xz --check=crc32 --lzma2=dict=1MiB "$OUT/modules/${mod##*/}"
done
modinfo -p "$OUT/modules/brcmfmac.ko.xz" | grep '^kai_ap_ifname_policy:'
modinfo -p "$OUT/modules/brcmfmac.ko.xz" | grep '^kai_scan_trace:'
grep -Fq 'KAI_RSDB v12a named allocation' "$OUT/rsdb-diagnostics.patch"
grep -Fq 'KAI_SCAN v12a stage=' "$OUT/rsdb-diagnostics.patch"
modinfo -p "$OUT/modules/brcmfmac.ko.xz" | grep '^kai_ap_teardown_guard:'
grep -Fq 'post-stop-rejected' "$OUT/rsdb-diagnostics.patch"
grep -Fq 'KAI_LIFE v12b join target=' "$OUT/rsdb-diagnostics.patch"
cp "$ROOT/research/rsdb-install-v12b.sh" "$OUT/"
cp "$ROOT/research/installed-patch-hashes.txt" "$OUT/"
cp "$ROOT/research/RSDB-v12b-build.md" "$OUT/README.md"
printf 'kernel=%s\nupstream=%s\nrevision=12b\n' "$KVER" "$UPSTREAM" > "$OUT/build-info.txt"
(cd "$OUT" && sha256sum modules/*.ko.xz rsdb-install-v12b.sh rsdb-diagnostics.patch README.md build-info.txt installed-patch-hashes.txt > SHA256SUMS)
