# BCM4364 RSDB v4 — opt-in APSTA initialization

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

For an existing v3 installation (keep the original backup and exact v3 package):

    sudo bash rsdb-install.sh upgrade-v3 /path/to/extracted/v3
    sudo reboot

Rollback to v3 from the v4 package: sudo bash rsdb-install.sh rollback-v3. Existing rollback-v2 and original rollback remain available.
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
