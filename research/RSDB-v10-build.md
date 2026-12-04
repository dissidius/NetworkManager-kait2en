# V10 — explicit AP WLC index research

Kernel 7.3.6-300.fc45.x86_64; KaiT2en wireless patches pinned to 7556552a9c4188f774b517f9da2e75dfd4abb803. All V9 diagnostics and rollback retained.

## Evidence
V9 D: channel 2 STA stayed at 0x1002 through AP channel setup and legacy UP; after SET_SSID it read 0xd024 (channel 36), gateway traffic failed, and early BSS teardown allowed recovery without observed firmware reset. V9 C2/C3 validated SCC with BSS-specific shutdown. Do not repeat identical cross-band activation blindly.

Linux v7.3.6 cfg80211.c includes wl_interface_create_v3 (28 bytes fixed header), wlc_index at offset 7 and flags at offset 8. Standard request sets flags=0x2 and does not select a core. Broadcom vendor wlioctl.h documents WL_INTERFACE_WLC_INDEX_USE as bit 2, optional WLC index. Vendor wl_cfg80211_interface_ops also zeroes len/fixed_len in its v3 creation request, so V10 keeps these unchanged rather than introducing a second ABI change. Vendor v2 response describes version, length, MAC, BSS and interface indices, not actual WLC assignment. Raw response prefix is diagnostic only; it may reflect an echoed request or incomplete reply. Successful create/event does not prove core selection or physical simultaneous radios.
- https://github.com/gregkh/linux/blob/v7.3.6/drivers/net/wireless/broadcom/brcm80211/brcmfmac/cfg80211.c
- https://github.com/StreamUnlimited/broadcom-bcmdhd-4359/blob/master/include/wlioctl.h
- https://github.com/StreamUnlimited/broadcom-bcmdhd-4359/blob/master/wl_cfg80211.c

## Changes
kai_ap_wlc_index=-1 (default): unchanged existing AP create sequence, v3 request/result diagnostics on exact device. 0 or 1: exact PCI 14e4:4464 rev04, subsystem 106b:07bf, FWID 01-68d7ff80, connected primary station, firmware RSDB feature and APSTA readback 1, legacy start and BSS stop required. Skip v1/v2 (previously rejected on this target), query version, require version 3 and issue existing v3 request with flags 0x6 and requested index. No unpinned fallback or retries after explicit failure. Kernel interface combination/regulatory checks unchanged. No new undocumented iovar, firmware edits or NVRAM changes.

## Installation and staged tests
Installer requires V9 defaults (all kai flags removed, reboot) and exact V9 artifact, checks checksums and previous rollback snapshots, saves v9-before-v10. Default V10 boot first: no AP; verify kai_ap_wlc_index=-1, normal STA connectivity and firmware logs. Then SCC control with APSTA, probe, BSS stop on and otherwise normal settings; no explicit core selection. Confirm V10 request/result and teardown. Next, only on authorized private network indoors with recovery connectivity available: opt-in core 1 (hypothesis, not verified band mapping) with APSTA/probe/BSS stop, in-band advertisement omitted and RSDB mode untouched. Isolate creation first: create AP interface without starting a hotspot, inspect logs and primary channel/connectivity, remove once. If rejected, partial creation, unexpected firmware errors, channel change or crash, stop and review logs. Only after successful creation-only test consider separate cross-band activation with immediate abort on channel collapse. Do not blindly try alternate indices. Core request success is not proof of physical assignment. Preserve working SCC configuration.
Offline rollback: sudo bash /var/lib/kait2en-rsdb-diagnostics/7.3.6-300.fc45.x86_64/v9-before-v10/rollback.sh rollback (remove all experimental boot args before reboot).
