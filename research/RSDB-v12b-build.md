# V12b — disposable secondary AP lifecycle experiment

Base V12a commit 8ed447fb08e2cd58f886d1d362c0eb82e7114c61, kernel 7.3.6-300.fc45.x86_64, exact upstream 7556552a9c4188f774b517f9da2e75dfd4abb803 and 27 verified wireless patches. NetworkManager unchanged.

## Evidence (2026-12-10)

T1 quiet 2.4 GHz SCC: WPA2/DHCP/normal internet confirmed throughout, zero primary STA requests in client window, no crash. AP shutdown 14:44:52; TX-status wait timeout; repeated AP-to-STA validation -16; NM randomized the stopped AP's scan MAC at 14:44:55.806, secondary scan submitted 14:44:55.832, aborted 14:44:56.448, interface_remove returned 0 14:44:56.488. Normal restoration of original 5 GHz STA then failed with status 16 twice. Radio cycle plus explicit BSSID selection restored STA without firmware/module reload. Neither component of recovery tested independently. No assertion that scan caused failure.

Upstream brcmf_bss_connect_done uses profile->bssid even on failed connection; stale reported BSSID is not proof of a wrong join target. Existing flowring timeout path forces outstanding_tx to zero before ring delete; do not alter ring ownership, counter or timeout without evidence. Existing combination validation must not be bypassed. V12a T3 cross-band crash and T4 intermittent degradation remain unresolved.

## Changes

- kai_ap_teardown_guard bool, read-only runtime, default false. Requires V12a name policy enabled, exact PCI/FWID, named secondary kai-scc or kai-cross, non-primary interface and BSS index. Mark vif only after successful existing V5 BSS-disable path. Reject later scan requests on that stopped vif with -EBUSY, before scan state changes. Disposable names single-use with guard enabled; delete/recreate to activate again. No primary STA scan policy, no new firmware transactions or scan cancellation, no bypass of AP startup HT coexistence/DFS or interface type validation. Does not prevent NM changing the AP MAC or other commands. It is an isolated test, not production fix.
- Existing kai_scan_trace additionally records primary join target, previous profile BSSID, channel count/chanspec, join return and firmware event address versus reported BSSID/status. No SSID, secrets or raw pointer output. These opt-in diagnostic logs contain local BSSIDs; redact before publishing. No association semantics changed.
- Installer uses explicit umask 022 for depmod and dracut in install/rollback; preserve exact V12a snapshot and all prior boot arguments. Only new teardown guard removed on rollback.

## Qualification

Compile on exact pinned kernel; verify module parameters, patch and checksums. No installation until CI succeeds. Verify baseline with guard off first; use grubby for every boot-arg change. Next controlled T1 quiet test with guard enabled and verified restore fallback, same network/channel/width as previous. Compare blocked secondary scan, remaining -16 and txstatus messages, primary join target/event/reported BSSID, actual Wi-Fi route and usability. Avoid repeated known crash cases; stop on firmware trap. A successful restore with recovery fallback is not a clean lifecycle pass. Power-saving A/B and cross-band crash isolation remain separate; no benchmarks unless requested.
