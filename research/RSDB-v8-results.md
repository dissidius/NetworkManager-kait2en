# RSDB V8 hardware results — 2026-12-03

Kernel 7.3.6-300.fc45.x86_64; KaiT2en 7556552a9c4188f774b517f9da2e75dfd4abb803; V8 workflow head 47fc759c4da9c62d29ff8d1c5481cf828aab3f36, run 47100421934. Exact V7-to-V8 installer checks and offline rollback snapshot passed.

## A and B

A: all experimental flags disabled, normal STA connection, 20/20 internet responses, no reported crash. B: forced mode 1, APSTA and probe enabled, new guarded preinit DOWN enabled. DOWN returned 0, APSTA remained 1, baseline mode words (0,1) unchanged. Eight-byte SET returned 0 but immediate and post-normal-UP readback both (0,1). Normal UP returned 0. 30/30 internet responses, no reported crash; no AP activated. The missing DOWN operation alone does not explain failed forced-mode readback. No repeat SET or hotspot activation warranted in this state. Experimental stored boot flags removed after B.

## Capability inspection

Firmware ID 01-68d7ff80, BCM4364 B3, Apple subsystem 106b:07bf, board 081d/1770, PHY revision 26, core revision 58. debugfs fwcap explicitly contains rsdb, dualband, awdl. Driver features include RSDB and AWDL; quirk AWDL_NO_SDB set. NVRAM aa2g=aa5g=txchain=rxchain=0x7; no direct RSDB override found in selected key filter. These masks do not establish independent RF slices. PCI runtime control on, status active, suspended time zero; ASPM powersave and L0s/L1 enabled. This does not establish firmware deep-sleep state. Firmware and NVRAM untouched.

## V9 research direction

Pinned KaiT2en patch 0010 (AWDL vendor commands) documents a BCM4364 firmware trap with the SDB slot_bss form while STA is on 5 GHz. Its quirk changes only AWDL slot allocation, not general RSDB; retain it. Pinned patch 0027 negotiates in-band deep sleep based on shared flags and control-ring mailbox, enabling host capability BRCMF_HOSTCAP_DS_INBAND_DW for BCM4364/4377. V9 candidate: an opt-in exact-device guard preventing that host capability negotiation and a diagnostic logging actual negotiation state, preserving default behavior; test normal STA before any AP. Do not conflate in-band deep sleep, PCI runtime PM, and PCIe ASPM. No proof that power management caused earlier AXI traps. Separate controlled same-channel and cross-band tests, with explicit safety gate before AP activation; do not bypass cfg80211 or alter calibration, country, tx power, AWDL quirk, firmware files. V9 code not implemented by this documentation commit.
