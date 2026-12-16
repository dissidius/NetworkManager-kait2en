#!/usr/bin/env bash
set -Eeuo pipefail
export LC_ALL=C
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KVER=7.3.8-300.fc45.x86_64
VER=7.3.8
REL=300.fc45
UPSTREAM=1a4aa1c14ac179f43d55f5c8bbe926db051066f5
KOJI="https://kojipkgs.fedoraproject.org/packages/kernel/$VER/$REL"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
OUT="$ROOT/out"
[[ ! -e "$OUT/modules" ]]
mkdir -p "$OUT/modules" "$W/srpm" "$W/unpacked"
: "${GITHUB_SHA:?Missing CI commit SHA}"
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]]
dnf5 -y install gcc make git-core patch cpio curl elfutils-libelf-devel \
    openssl-devel flex bison bc perl python3 tar xz kmod binutils rpm-build dwarves
curl --fail --retry 3 -L "$KOJI/x86_64/kernel-devel-$KVER.rpm" -o "$W/devel.rpm"
rpmkeys --define '_pkgverify_level digest' --checksig --nosignature "$W/devel.rpm"
dnf5 -y install "$W/devel.rpm"
[[ "$(rpm -q --qf '%{VERSION}-%{RELEASE}.%{ARCH}' "kernel-devel-$KVER")" = "$KVER" ]]
curl --fail --retry 3 -L "$KOJI/src/kernel-$VER-$REL.src.rpm" -o "$W/source.rpm"
rpmkeys --define '_pkgverify_level digest' --checksig --nosignature "$W/source.rpm"
(cd "$W" && sha256sum devel.rpm source.rpm) > "$OUT/fedora-input-SHA256SUMS"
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
[[ "$(git -C "$W/upstream" rev-parse HEAD)" = "$UPSTREAM" ]]
patchdir="$W/upstream/patches/runtime/wireless"
mapfile -t patches < <(grep -vE '^$|^#' "$patchdir/series")
[[ "${#patches[@]}" = 27 ]]
cp "$patchdir/series" "$OUT/official-patch-series.txt"
(cd "$patchdir" && sha256sum series "${patches[@]}") > "$OUT/official-patch-SHA256SUMS"
for i in "${!patches[@]}"; do
    p="${patches[i]}"
    [[ "$p" =~ ^[0-9]{4}-[A-Za-z0-9._-]+\.patch$ ]]
    [[ "$p" == "$(printf '%04d' "$((i+1))")-"* ]]
    if patch -d "$tree" -p1 --dry-run --batch --forward --fuzz=3 --no-backup-if-mismatch < "$patchdir/$p" >/dev/null; then
        patch -d "$tree" -p1 --batch --forward --fuzz=3 --no-backup-if-mismatch < "$patchdir/$p"
    elif patch -d "$tree" -p1 --dry-run --batch --reverse --fuzz=3 --no-backup-if-mismatch < "$patchdir/$p" >/dev/null; then
        echo "Already present: $p"
    else
        echo "Patch mismatch: $p" >&2; exit 1
    fi
done
broad="$tree/drivers/net/wireless/broadcom/brcm80211"
files=(common.c common.h cfg80211.c)
for f in "${files[@]}"; do
    cp "$broad/brcmfmac/$f" "$W/$f.original"
done
python3 -m py_compile "$ROOT/research/b2-l6-port.py"
python3 "$ROOT/research/b2-l6-port.py" "$broad/brcmfmac"
cp "$broad/brcmfmac/cfg80211.c" "$W/cfg80211.l6"
python3 -m py_compile "$ROOT/research/b2-l9-bss-stop.py"
python3 "$ROOT/research/b2-l9-bss-stop.py" "$broad/brcmfmac"
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c "$W/cfg80211.l6" --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c "$broad/brcmfmac/cfg80211.c" > "$OUT/l9-only.patch" || [[ $? = 1 ]]
grep -Fq "KAI_L9 bss disable" "$OUT/l9-only.patch"
cp "$broad/brcmfmac/cfg80211.c" "$W/cfg80211.l9"
python3 "$ROOT/research/b2-l10-alloc.py" "$broad/brcmfmac"
diff -u --label a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c "$W/cfg80211.l9" --label b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c "$broad/brcmfmac/cfg80211.c" > "$OUT/l10-only.patch" || [[ $? = 1 ]]
grep -Fq 'iface_v3.wlc_index = 1;' "$OUT/l10-only.patch"
grep -Fq 'KAI_L10 WLC=1 request' "$OUT/l10-only.patch"
: > "$OUT/b2-l10.patch"
for f in "${files[@]}"; do
    diff -u --label "a/drivers/net/wireless/broadcom/brcm80211/brcmfmac/$f" "$W/$f.original" \
        --label "b/drivers/net/wireless/broadcom/brcm80211/brcmfmac/$f" "$broad/brcmfmac/$f" \
        >> "$OUT/b2-l10.patch" || [[ $? = 1 ]]
done
[[ "$(grep -c '^--- a/' "$OUT/b2-l10.patch")" = 3 ]]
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
modinfo -p "$OUT/modules/brcmfmac.ko.xz" > "$OUT/module-parameters.txt"
[[ "$(grep '^kai_' "$OUT/module-parameters.txt" | cut -d: -f1 | sort)" = "$(printf '%s\n' kai_apsta kai_apsta_restore kai_bss_stop kai_l10_cross)" ]]
cp "$ROOT/research/b2-l6-port.py" "$OUT/"
cp "$ROOT/research/b2-l9-bss-stop.py" "$OUT/"
cp "$ROOT/research/b2-l10-alloc.py" "$OUT/"
cp "$ROOT/research/B2-L10-build.md" "$OUT/README.md"
printf 'kernel=%s\nupstream=%s\ncommit=%s\nrevision=B2-L10\n' "$KVER" "$UPSTREAM" "$GITHUB_SHA" > "$OUT/build-info.txt"
rpm -q gcc glibc rpm "kernel-devel-$KVER" > "$OUT/build-environment.txt"
(cd "$OUT" && sha256sum modules/*.ko.xz b2-l10.patch l9-only.patch l10-only.patch b2-l10-alloc.py b2-l6-port.py b2-l9-bss-stop.py README.md build-info.txt build-environment.txt official-patch-series.txt official-patch-SHA256SUMS fedora-input-SHA256SUMS module-parameters.txt > SHA256SUMS)
