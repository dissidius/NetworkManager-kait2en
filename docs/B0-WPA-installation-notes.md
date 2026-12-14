# B0-WPA installation and provenance notes

The December 14 WPA-only build (run 49319067254, artifact 16772177242, head 874bfa755940dfbd58f2fa352a2e796153bdd358) remains unchanged. Its archive SHA-256 is `541a3cfe6fd2bd837c466f3e4b58f8a3677ee5f271f62481708ac55db51b462c`.

The original manifest has a blank Commit field because git rev-parse encountered the runner's repository ownership check inside an echo substitution. For this exact historical artifact only, the corrected installer V3 independently checks GitHub artifact ID, run ID, head SHA and published digest, verifies the downloaded archive against its pinned digest, then verifies the internal SHA256SUMS. Do not accept a missing commit for a new artifact. New builds must use the workflow's validated GITHUB_SHA and checked-out commit.

The second installation issue was the wrapper's parsing of the text printed by RPM 6.1 signature checks. Do not grep for older signature success strings. Use the return status of rpmkeys with an explicit verification policy:

```sh
# For the official Fedora rollback RPMs, require signatures AND digests.
rpmkeys --define '_pkgverify_level all' --checksig original/NetworkManager-1.58.1-3.fc45.x86_64.rpm original/NetworkManager-wifi-1.58.1-3.fc45.x86_64.rpm
# For experimental unsigned RPMs only, after pinned artifact/provenance verification:
rpmkeys --define '_pkgverify_level digest' --checksig --nosignature patched/NetworkManager-1.58.1-3.fc45.x86_64.rpm patched/NetworkManager-wifi-1.58.1-3.fc45.x86_64.rpm
```

These are verification steps, not a standalone installer. Retain the signed stock rollback RPMs, verify the current installed payload against the rollback package metadata, test the transaction, install the exact matching package pair with replacepkgs and the narrowly scoped digest verification policy, restart NetworkManager locally with wired recovery available, and verify installed payload and route. Never disable signature verification globally.

V3 completed the transaction on the target machine. Subsequent primary AP tests succeeded on both 2.4 and 5 GHz, with Ethernet sharing and without an uplink. This is not a claim of concurrent AP/STA qualification.

The provenance repair changes CI metadata only, not the original compatibility quirk or build source. The correction commit uses skip ci to avoid unnecessary recompilation; future source/workflow changes retain their push trigger.
