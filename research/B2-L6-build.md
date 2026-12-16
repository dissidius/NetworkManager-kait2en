# B2-L6: isolated APSTA lifecycle port

Target: Fedora 45 kernel 7.3.8-300.fc45.x86_64, KaiT2en commit
1a4aa1c14ac179f43d55f5c8bbe926db051066f5 (27 official wireless patches).
Historical source: V4 c22ee853ac38f02f1805534a48611652b2537613
and V11a restoration from research/v12b-lifecycle, with V10 exact
PCI/firmware guard. No inherited experimental instrumentation chain.
Only common.c, common.h, and cfg80211.c are changed.

Both read-only module parameters default false:
- kai_apsta: preinit read/enable/read once before normal mpc setup.
- kai_apsta_restore: conditional primary AP restoration within the existing
  DOWN/UP window; requires kai_apsta and the original V11a eligibility checks.
  Does not add DOWN/UP operations or change legacy error return values.

Scope: PCI 14e4:4464 subsystem 106b:07bf revision 04, FWID 01-68d7ff80.
No secondary BSS start/stop changes, explicit WLC allocation, RSDB mode
changes, scan guards, power-management changes, Bluetooth replacement,
regulatory changes, or NetworkManager changes.

Historical V4/V11a results are not hardware qualification of this port.
L3/L4 live SET rejected; L5 explicit DOWN permitted SET but subsequent
normal STA recovery failed. Do not repeat a manual DOWN/UP cycle.

CI builds five matched Wi-Fi modules, checks vermagic, checks exactly the
two experimental parameter names, and records the exact GitHub commit,
upstream patch hashes, Fedora Koji input digests and generated diff.
Koji inputs are retrieved from exact HTTPS paths and checked for RPM
payload digests; a recorded hash is not independent signature attestation.
No install script in this artifact: review CI, compare official patch
hashes against the machine, verify signatures/boot policy and prepare
offline rollback separately before any installation. Do not change
Secure Boot or global package verification policy.

Qualification order (with authorized test network and backup connection):
1. Default-off boot: verify STA and baseline module identity.
2. Early APSTA only: verify preinit and post-association readback.
3. Compare primary AP lifecycle with restoration off versus on.
4. Test secondary AP creation/start/stop separately; if teardown loses STA,
   review V5 secondary BSS handling before new traffic tests.
5. Repeat controlled functional traffic with WPA-only B0-WPA unchanged.
No local compilation. No automatic installation or reboot.
