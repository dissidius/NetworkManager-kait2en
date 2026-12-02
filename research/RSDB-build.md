# BCM4364 RSDB v5 — secondary AP lifecycle experiments

Exact Fedora 45 kernel 7.3.6-300.fc45.x86_64; pinned KaiT2en commit
fd6338bd7c12eb5fdebe9b08bcaa035cca6f586d; 27 patch hashes from the December 1 updated installation enforced. Compare the current installed patch set with this manifest before using the build; kernel upgrades can coincide with patch updates.
Source RPM + kernel-devel from Fedora Koji. Diagnostic changes only:
allowlisted lifecycle firmware command and IOVAR status logging; scalar
chanspec/apsta/rsdb_mode raw words when exactly 4 bytes. RSDB mode ABI is not assumed.
Adds bounded read-only firmware state snapshots on secondary RSDB AP start/stop and event metadata. One opt-in APSTA initialization write on matching Apple BCM4364 hardware; no regulatory changes, no raw security buffers. Extra reads can alter timing; compare to v2. Existing driver may have unrelated verbose debugging;
do not enable FIL hex-dump logging.

The five Wi-Fi modules are rebuilt as a set. No Bluetooth, NetworkManager
or persistent KaiT2en hook changes. Unsigned experimental modules; existing
custom module acceptance/signing policy still applies. Do not disable
Secure Boot or change kernel policy to install. Build success is not
hardware validation. Use wired fallback and know how to boot a previous
kernel or rescue environment before installation. No module hot unload.
Verify SHA256SUMS and review generated patch before installation.

Fresh installation only: sudo bash rsdb-install.sh install

For an existing v4 installation (keep the original backup and exact v4 package):

    sudo bash rsdb-install.sh upgrade-v4 /path/to/extracted/v4
    sudo reboot

Rollback to v4 from the v5 package: sudo bash rsdb-install.sh rollback-v4. Rollback-v3 remains available. Existing rollback-v2 and original rollback remain available.
Original stock rollback remains available at the documented path below.

Recreate ap0 after reboot if absent:
    sudo iw dev wlp5s0 interface add ap0 type __ap
    sudo ip link set ap0 up
    sudo nmcli device set ap0 managed yes

Test working SCC then failing cross-band once. After each test:
    iw dev
    iw dev wlp5s0 link
    sudo journalctl -k -b --no-pager | grep KAI_RSDB

Offline rollback:
    sudo /var/lib/kait2en-rsdb-diagnostics/7.3.6-300.fc45.x86_64/rollback.sh rollback
    sudo reboot

Rollback preserves backup. To reinstall after successful rollback, manually
archive the backup directory first. If boot fails, use another kernel or
rescue environment and restore the five backed-up files to the original
module directory for the target kernel, then depmod and regenerate its
initramfs. The script intentionally rejects other running kernels.

## December 1 baseline
Firmware feature mask 040c38a4 unchanged, quirk mask 00000004 AWDL_NO_SDB. Upstream patch 0010 documents a BCM4364 firmware trap with AWDL SDB slot_bss while STA is on 5 GHz. This AWDL-specific quirk does not disable general RSDB and does not prove the AP+STA failure shares its cause. Retest unmodified upstream driver before using the diagnostic build. Ten patch hashes changed versus the original baseline. v4 adds only the opt-in APSTA initialization write.

## v2 findings (December 1)
Standalone 5 GHz AP and both clients worked before installing v2. Cross-band AP starts but has no clients; both channel words read back correctly after STA rejoin. Deep debug showed primary LINK down before host DISASSOC on AP stop, not a reason to suppress disassociation blindly. Secondary AP teardown issues SET_SSID, DOWN, SET_AP and UP; investigate scope before any behavior change. v3 captures raw mode, APSTA, channels at start entry, before UP, start exit, stop entry, before DOWN, stop exit. Event metadata avoids verbose event payloads. No proof of physical dual-radio operation yet. Do not publish personal logs.

## V4 experiment

Default OFF (kai_apsta=N). Install, reboot normally, and confirm normal Wi-Fi. Enable for one boot by appending brcmfmac.kai_apsta=1 to the Linux kernel command line in the GRUB edit screen (no persistent boot setting). Verify with sudo cat /sys/module/brcmfmac/parameters/kai_apsta. Exact PCI guard 14e4:4464 subsystem 106b:07bf. Only after a successful initial zero read, attempt apsta=1 once during preinit and verify readback. Failed firmware requests are logged, not used to abort normal initialization. No changes to rsdb_mode, AP lifecycle, regulatory settings or security. If the opt-in fails, reboot normally without the argument; if needed restore v3. Additional firmware writes can cause reset or Wi-Fi failure. Do not disable module signing or Secure Boot. Build success is not hardware validation.

Motivation: https://lists.openwall.net/netdev/2022/07/22/159 (CYW89359, different chipset; not an upstream-approved BCM4364 fix).

V3 evidence: rsdb_mode and apsta read 0 at all six AP lifecycle snapshots. STA link loss before AP UP, after secondary configuration; STA link loss during AP DOWN sequence. v4 changes only initialization to test causality; no guarantee of independent channels. Test default-off and opt-in with identical WPA2 cross-band profile. Keep original v2 and stock snapshots intact; never overwrite them. Record actual AP client association and data transfer, not just channel readbacks.

## V5 controlled experiments (December 2)

V4 enabled APSTA on exact Apple BCM4364. Both phones completed WPA2 and DHCP in repeat test, but STA lost link, AP clients were unstable, and no internet was available until AP stopped. At start-before-up STA channel 1 and AP channel 36 were distinct; at start-exit both reported channel 36. APSTA remained 1, RSDB raw 0. Shutdown returned firmware -26 for SET_AP and -11 for DISASSOC; repeated interface validation -16. No proof of actual dual-radio operation. Tests were on different uplinks than v3. No private logs included.

All modes default off. Use one-boot GRUB editing only. First validate default-off normal STA. Then compare on same uplink/BSSID, same AP channel/width/security with brcmfmac.kai_apsta=1 and no other flags. Extra bounded snapshots after UP, before SSID, after SSID. Next compare brcmfmac.kai_apsta=1 brcmfmac.kai_bss_start=1 (skip UP only, legacy SET_SSID). If needed, brcmfmac.kai_apsta=1 brcmfmac.kai_bss_start=2 (skip UP, BSS-specific ssid then bss enable). Separate shutdown experiment brcmfmac.kai_bss_stop=1 with APSTA enabled; combine with start mode 2 for scoped shutdown of scoped startup. Test one variable at a time; use normal reboot without args if network fails. Firmware may reject any command. A failed BSS disable returns error, no silent legacy reset fallback; reboot normally if needed. Firmware key handling, regulatory settings, AP mode selection, chanspec setting, and interface combination validation are unchanged. Existing shared MPC/ARP/ND handling retained; further investigation may be required. No rsdb_mode write or forced SCC. Hardware guard matches 14e4:4464/106b:07bf, secondary non-MBSS AP, RSDB feature, primary STA role, successful apsta=1 readback. Unsupported modes fall back to legacy and log effective mode. No private log publishing. Check sysfs kai_apsta, kai_bss_start and kai_bss_stop and KAI_RSDB v5 requested/effective logs. Prior snapshots untouched; v4-before-v5 verifies exact v4 package and installed modules. Build success is not runtime validation.

Reference for lifecycle concept: https://lkml.rescloud.iu.edu/hypermail/linux/kernel/2207.2/08140.html (CYW89359, different firmware; experimental adaptation, not upstream approval).
