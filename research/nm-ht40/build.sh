#!/usr/bin/env bash
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
nvr=1.58.1-3.fc45
baseline="$root/ht40-baseline"
out="$root/ht40-out"
top="$root/ht40-work/rpmbuild"
mkdir -p "$top"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS} "$out"
exec > >(tee "$out/build.log") 2>&1
cd "$baseline"
sha256sum -c SHA256SUMS
srpm="$baseline/patched/NetworkManager-$nvr.src.rpm"
test -s "$srpm"
rpm -qp --qf '%{NAME} %{VERSION}-%{RELEASE}\n' "$srpm" | grep -Fx "NetworkManager $nvr"
# Reuse the exact earlier experimental source package, not a mutable mirror.
rpm -ivh --define "_topdir $top" "$srpm"
cmp "$top/SOURCES/kait2en-apply-quirk.py" "$root/scripts/apply-quirk.py"
cp "$root/research/nm-ht40/apply-signed-ht40.py" "$top/SOURCES/kait2en-apply-signed-ht40.py"
python3 - "$top/SPECS/NetworkManager.spec" <<'PY'
from pathlib import Path
import re,sys
p=Path(sys.argv[1])
s=p.read_text()
assert not re.search(r"(?im)^Source9998\s*:",s)
old="Source9999: kait2en-apply-quirk.py"
assert s.count(old)==1
s=s.replace(old,old+"\nSource9998: kait2en-apply-signed-ht40.py")
old='python3 "%{SOURCE9999}" "%{_topdir}/kait2en-generated.patch"'
assert s.count(old)==1
s=s.replace(old,old+'\npython3 "%{SOURCE9998}" "%{_topdir}/kait2en-signed-ht40.patch"')
p.write_text(s)
PY
dnf5 -y builddep "$srpm"
dnf5 -y install bpftool libbpf-devel
cd "$root"
rpmbuild -ba --define "_topdir $top" "$top/SPECS/NetworkManager.spec"
# Explicitly run the real native supplicant test, even if Fedora's %check
# selection changes. A missing/ambiguous Meson test target is a hard failure.
python3 - "$top/BUILD" <<'PY'
import json,re,subprocess,sys
from pathlib import Path
matches=[]
for p in Path(sys.argv[1]).rglob("intro-tests.json"):
    for test in json.loads(p.read_text()):
        if test.get("name")=="supplicant/test-supplicant-config":
            matches.append((p.parent.parent,test["name"]))
assert len(matches)==1, matches
build,name=matches[0]
subprocess.run(["meson","test","-C",str(build),"--no-rebuild","--print-errorlogs",name],check=True)
# Confirm the added case actually ran, rather than accepting a skipped test.
log=(build/"meson-logs/testlog.txt").read_text()
assert re.search(r"(?m)^ok \d+ /supplicant-config/ap-signed-ht40\s*$",log), "signed test not observed passing"
PY

mkdir -p "$out"/{previous,patched,stock}
for name in NetworkManager NetworkManager-wifi; do
    f="$name-$nvr.x86_64.rpm"
    for src in "$baseline/patched/$f" "$baseline/original/$f" "$top/RPMS/x86_64/$f"; do
        test -s "$src"
        rpm -qp --qf '%{NAME} %{VERSION}-%{RELEASE} %{ARCH}\n' "$src" | grep -Fx "$name $nvr x86_64"
    done
    cp "$baseline/patched/$f" "$out/previous/"
    cp "$baseline/original/$f" "$out/stock/"
    cp "$top/RPMS/x86_64/$f" "$out/patched/"
done
cp "$top/SRPMS/NetworkManager-$nvr.src.rpm" "$out/patched/"
cp "$top/kait2en-generated.patch" "$top/kait2en-signed-ht40.patch" "$out/"
cmp "$baseline/kait2en-generated.patch" "$out/kait2en-generated.patch"
cd "$out"
sha256sum previous/*.rpm patched/*.rpm stock/*.rpm *.patch > SHA256SUMS
echo "HT40 candidate build and native tests complete."
