# V12a experimental AP allocation and scan tracing

Base: research/mcc 0ddd33de9c5c80d7cd4c9f560fa04ee7d0cffbb6, exact V11a stack; kernel 7.3.6-300.fc45.x86_64; KaiT2en upstream 7556552a9c4188f774b517f9da2e75dfd4abb803 and the 27 installed wireless patch hashes. No NetworkManager change.

## Evidence and scope

W1/W2: default allocation (-1), exact SCC 2.4 GHz ch2/20 and 5 GHz ch48/80, user confirmed internet and 60-second observations. W4/W5: default cross-band changes reported STA chanspec at SSID activation. X5/X4: explicit WLC 1 preserves independent chanspecs, user confirmed internet and 60-second observations. X4 failed once before start_ap in HT_SCAN; root cause of missing scan completion is not established. F4/F2 firmware traps on prior explicit1 configurations are not conclusively resolved. RSDB readback 0 does not prove physical radio independence.

## Experimental interface

Two new read-only module booleans, default false: kai_ap_ifname_policy and kai_scan_trace. Existing kai_ap_wlc_index is unchanged and remains read-only. When name hints are enabled on exact PCI subsystem/revision/FWID only:
- Exact new AP interface name kai-scc selects firmware-default allocation (-1).
- Exact new AP interface name kai-cross selects explicit index 1.
- Other names retain legacy module parameter behavior.
- Existing explicit1 guard and no-fallback behavior retained. Named SCC uses normal v1/v2/v3 negotiation after checking connected primary STA, feature and APSTA eligibility.
- This is a privileged research ABI, not automatic channel validation. Do not use names unless the caller has chosen the appropriate AP chandef; no live core reassignment. No changes to firmware command payload layout, BSS lifecycle, APSTA restoration, regulatory behavior or scan handling.
- Trace is independently opt-in, logs request, submission result, terminal event, completion, abort, timeout worker and removal. Owner classification is a point-in-time snapshot; saved owner is not dereferenced. No new firmware transactions or retries, no scan suppression, no partial-result flood. No SSIDs, MACs or pointer values logged by new scan tracing.
- Ordinary interfaces and devices keep V11a behavior when new booleans are disabled.

## Qualification

CI must build and validate module vermagic, parameters and artifact hashes. Hardware testing remains mandatory. Installer compares all installed modules byte-for-byte against the verified V11a artifact and retains independent rollback. Boot changes only via grubby. First reboot new flags off, verify ordinary Wi-Fi and existing baseline. Then enable both options using grubby on only the pinned kernel and reboot once. In one boot use exact named interfaces for SCC and cross-band tests, no changes to kai_ap_wlc_index between tests; verify full chanspec, original STA link/route, client auth and DHCP, user confirms internet with Huawei mobile data off, observe 60 seconds, remove AP, restore original Wi-Fi. Stop after firmware trap, unexpected STA move or cleanup failure; no blind retries or benchmarks. Ethernet/standalone, MCC, actual HT40 where permitted, lifecycle, and production NM integration remain pending.

Rollback restores exact V11a and removes only the two new arguments through grubby. It does not change kai_ap_wlc_index or any existing boot arguments.
