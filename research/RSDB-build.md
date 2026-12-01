# BCM4364 RSDB diagnostic build 3 — lifecycle readbacks

Exact Fedora 45 kernel 7.3.6-300.fc45.x86_64; pinned KaiT2en commit
fd6338bd7c12eb5fdebe9b08bcaa035cca6f586d; 27 patch hashes from the December 1 updated installation enforced. Compare the current installed patch set with this manifest before using the build; kernel upgrades can coincide with patch updates.
Source RPM + kernel-devel from Fedora Koji. Diagnostic changes only:
allowlisted lifecycle firmware command and IOVAR status logging; scalar
chanspec/apsta/rsdb_mode raw words when exactly 4 bytes. RSDB mode ABI is not assumed.
Adds bounded read-only firmware state snapshots on secondary RSDB AP start/stop and event metadata. No added firmware writes, no radio/regulatory changes, no raw security buffers. Extra reads can alter timing; compare to v2. Existing driver may have unrelated verbose debugging;
do not enable FIL hex-dump logging.

The five Wi-Fi modules are rebuilt as a set. No Bluetooth, NetworkManager
or persistent KaiT2en hook changes. Unsigned experimental modules; existing
custom module acceptance/signing policy still applies. Do not disable
Secure Boot or change kernel policy to install. Build success is not
hardware validation. Use wired fallback and know how to boot a previous
kernel or rescue environment before installation. No module hot unload.
Verify SHA256SUMS and review generated patch before installation.

Fresh installation only: sudo bash rsdb-install.sh install

For an existing v2 installation (keep the original backup and exact v2 package):

    sudo bash rsdb-install.sh upgrade ~/rsdb-diagnostics-v2
    sudo reboot

Rollback to v2 from the v3 package: sudo bash rsdb-install.sh rollback-v2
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
Firmware feature mask 040c38a4 unchanged, quirk mask 00000004 AWDL_NO_SDB. Upstream patch 0010 documents a BCM4364 firmware trap with AWDL SDB slot_bss while STA is on 5 GHz. This AWDL-specific quirk does not disable general RSDB and does not prove the AP+STA failure shares its cause. Retest unmodified upstream driver before using the diagnostic build. Ten patch hashes changed versus the original baseline. No firmware writes added.

## v2 findings (December 1)
Standalone 5 GHz AP and both clients worked before installing v2. Cross-band AP starts but has no clients; both channel words read back correctly after STA rejoin. Deep debug showed primary LINK down before host DISASSOC on AP stop, not a reason to suppress disassociation blindly. Secondary AP teardown issues SET_SSID, DOWN, SET_AP and UP; investigate scope before any behavior change. v3 captures raw mode, APSTA, channels at start entry, before UP, start exit, stop entry, before DOWN, stop exit. Event metadata avoids verbose event payloads. No proof of physical dual-radio operation yet. Do not publish personal logs.
