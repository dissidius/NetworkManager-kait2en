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
# Keep the Meson build tree until the explicit evidence checks finish.
rpmbuild -ba --noclean --define "_topdir $top" "$top/SPECS/NetworkManager.spec"
python3 - "$top/BUILD" "$out" <<'PY'
import json,re,shutil,subprocess,sys
from pathlib import Path
out=Path(sys.argv[2])
matches=[]
for p in Path(sys.argv[1]).rglob("intro-tests.json"):
    for test in json.loads(p.read_text()):
        if test.get("name","").split(":")[-1]=="supplicant/test-supplicant-config":
            matches.append((p.parent.parent,test["name"]))
assert len(matches)==1, matches
build,name=matches[0]
logs=build/"meson-logs"
for ext in ("txt","json"):
    shutil.copy2(logs/f"testlog.{ext}",out/f"full-suite.{ext}")
# Fedora's %check tolerates a failure. Explicitly allow only the exact
# preexisting failure observed in BOTH November and first HT40 builds.
rows=[json.loads(l) for l in (out/"full-suite.json").read_text().splitlines() if l.strip()]
bad=[r for r in rows if r.get("result")!="OK"]
assert len(rows)==87 and len(bad)==1, [(r.get("name"),r.get("result")) for r in bad]
assert bad[0].get("name","").split(":")[-1]=="src/libnm-glib-aux/tests/test-shared-general" and bad[0].get("result")=="FAIL",bad[0]
assert "test_nm_strdup_int" in str(bad[0]) and '(NULL == "0")' in str(bad[0]),bad[0]
assert any(r.get("name","").split(":")[-1]=="supplicant/test-supplicant-config" and r.get("result")=="OK" for r in rows)
# Run the complete native supplicant test suite again, and require the
# specific added test case to pass (not skip). Preserve both logs.
subprocess.run(["meson","test","-C",str(build),"--no-rebuild","--verbose","--print-errorlogs",name.split(":")[-1]],check=True)
for ext in ("txt","json"):
    shutil.copy2(logs/f"testlog.{ext}",out/f"supplicant-suite.{ext}")
log=(out/"supplicant-suite.txt").read_text()
assert re.search(r"(?m)^ok\s+\d+\s+/supplicant-config/ap-signed-ht40[ \t]*$",log), "signed test not observed passing"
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
sha256sum previous/*.rpm patched/*.rpm stock/*.rpm *.patch full-suite.* supplicant-suite.* > SHA256SUMS
echo "HT40 candidate build and native tests complete."
