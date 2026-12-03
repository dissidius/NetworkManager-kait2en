# BCM4364 RSDB v7 — opt-in firmware mode request

Exact Fedora 45 kernel 7.3.6-300.fc45.x86_64; pinned KaiT2en commit
7556552a9c4188f774b517f9da2e75dfd4abb803; 27 patch hashes from the December 1 updated installation enforced. Compare the current installed patch set with this manifest before using the build; kernel upgrades can coincide with patch updates.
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

Reference for lifecycle concept: https://lists.openwall.net/netdev/2022/07/22/158 (CYW89359, different firmware; experimental adaptation, not upstream approval).


## V6 read-only RSDB mode probe (December 2)

V5 Test A: APSTA=1, legacy UP and security steps preserve distinct channel readbacks; SET_SSID activates AP and primary channel readback collapses. Test C: mode 2 skips UP, BSS-specific SSID and enable both return success; readbacks collapse only after BSS enable. Reproduced on primary AP channels 36 and 40 (80 MHz same block). No stable independent-channel traffic. BSS disable returns success and skips the failing legacy SET_AP=0 operation; both shutdown paths recover when uplink autoconnect is enabled. Recovery times from first check ~15 vs ~24 seconds are single runs, not controlled performance proof. Earlier recovery failure confounded by disabled autoconnect. No identifying logs included.

Vendor comparison (not Apple ABI proof): https://android.googlesource.com/kernel/amlogic-tv-modules/dhd-driver/+/848138121a6d66498c71dde25d5c6adb34385126/bcmdhd.1.579.77.41.1.cn/include/wlioctl.h defines wl_config_t as two 32-bit words, config (-1 auto, 0 off, 1 on), status (0/1). https://nest-open-source.googlesource.com/manifest_repos/dhd-driver/+/5ebba93749cc647bdcf5c40b30237836c679c165/bcmdhd.101.10.361.x/dhd_config.c uses that structure for a SET. Do not assume Apple firmware has the same ABI. V6 makes no rsdb_mode writes and does not introduce DOWN/UP or force a mode.

V6 adds kai_rsdb_probe (default N, read-only module parameter). On exact PCI/subsystem 14e4:4464/106b:07bf only, when enabled, request two little-endian words at preinit before/after APSTA and existing AP lifecycle snapshots. Preserve v5 4-byte reads. PCIe MSGBUF logs actual firmware-reported reply_len for exact rsdb_mode GET_VAR (including existing scalar queries). Pair transport lines with probe lines; request_len includes IOVAR name and buffer, not reply length. If reply_len < 8 or errors, do not interpret word1 (may be residual request bytes). Even >=8 does not prove vendor semantics; correlate raw values across stages. No other firmware buffer dumps. No new firmware writes. Additional reads may affect timing. All v5 flags and hardware gates preserved.

Upgrade from exact V5 package:
    sudo bash rsdb-install.sh upgrade-v5 /path/to/extracted/v5
    sudo reboot
Rollback: sudo bash rsdb-install.sh rollback-v5; sudo reboot
Original and all prior snapshots preserved. Validate normal boot first, probe off. For the opt-in read-only boot use grubby on the exact running kernel (or one-time GRUB editor):
    sudo grubby --update-kernel="/boot/vmlinuz-$(uname -r)" --args="brcmfmac.kai_rsdb_probe=1"
    sudo reboot
Verify kai_rsdb_probe=Y, normal Wi-Fi, and remove persistent flag immediately (active until reboot):
    sudo grubby --update-kernel="/boot/vmlinuz-$(uname -r)" --remove-args="brcmfmac.kai_rsdb_probe=1"
    sudo journalctl -k -b --no-pager | grep 'KAI_RSDB v6'
Only after normal probe is validated, repeat with APSTA and same cross-band profile, keeping autoconnect enabled. No explicit RSDB write until actual response length and interpretation are examined. Build success is not hardware validation.


## V7 controlled configuration experiment (December 3)

Upstream synchronized to 7556552a9c4188f774b517f9da2e75dfd4abb803: compare against fd6338b shows two commits changing installer/docs only, not wireless patches. Build still enforces the same 27 hashes and exact Fedora 7.3.6-300.fc45.x86_64. If Fedora upgrade changes kernel, do not install this artifact; rebuild for the new exact kernel. If KaiT2en replaces V6 modules, exact-v6 upgrade will refuse; verify installed baseline before choosing a different installation path.

V6 A/B/C: all extended preinit and lifecycle reads returned (0,1); APSTA write changed 0 to 1 but neither word changed. Channel readbacks diverged until BSS enable then STA readback matched AP channel 36; 0% pre/post packet loss, 100% during AP. No independent-channel traffic demonstrated. Transport reply_len matched request_len; it does not prove exact structure size or physical radio state. No personal logs included.

Vendor reference: https://github.com/StreamUnlimited/broadcom-bcmdhd-4359/blob/master/include/wlioctl.h (wl_config_t config/status u32, auto=-1, off=0, on=1; auto mask also defined). https://github.com/StreamUnlimited/broadcom-bcmdhd-4359/blob/master/dhd_config.c (dhd_conf_rsdb_mode uses config and zero status, calls helper with down=true). V7 deliberately does NOT add DOWN/UP: if rejected, stop and assess separately. Apple ABI is not verified; request/readback does not prove active RSDB. Do not infer that word1=1 means physical concurrency.

New read-only module parameter kai_rsdb_mode defaults to -2 (no write); -1, 0, 1 are allowed experimental requests. Requires kai_rsdb_probe=1 and kai_apsta=1, matching exact PCI/subsystem, primary ifidx 0, confirmed APSTA=1 and exact V6 baseline (0,1) readback. One eight-byte little-endian SET per preinit, config requested and status zero. Immediate readback and existing lifecycle diagnostics; no retry, no global DOWN/UP, no regulatory or security changes. Failed or differing readback logged, normal initialization continues. Reboot without args to recover; fallback kernel/rescue available. No persistent firmware/NVRAM edits intended; runtime effects remain untested.

Upgrade from exact installed V6:
    sudo bash rsdb-install.sh upgrade-v6 /path/to/extracted/v6
    sudo reboot
Rollback to V6:
    sudo bash rsdb-install.sh rollback-v6
    sudo reboot
Prior backups preserved. Validate normal boot with mode=-2 before testing. First experiment request 1, with probe and APSTA enabled, no BSS mode flags initially; capture full boot logs and verify before AP activation. Remove boot args immediately after boot. If set/read fails or unexpected state, do not activate AP. If accepted, compare same cross-band profile and client traffic against V6; separate BSS lifecycle options as needed. Test auto (-1) separately only after evaluating first experiment.
