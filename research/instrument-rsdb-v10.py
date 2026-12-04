#!/usr/bin/env python3
"""V10: instrument existing interface_create v3 and opt in to a documented WLC index request."""
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).with_name("instrument-rsdb-v9.py")), str(root)], check=True)

def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"V10 expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

p = root / "cfg80211.c"
s = p.read_text()
s = once(s, '#define WL_INTERFACE_MAC_USE\t\t0x2', r'''#define WL_INTERFACE_MAC_USE		0x2
/* Broadcom vendor wlioctl.h: bit 2 enables optional wlc_index. */
#define KAI_V10_WLC_INDEX_USE		0x4
static int kai_ap_wlc_index = -1;
module_param(kai_ap_wlc_index, int, 0444);
MODULE_PARM_DESC(kai_ap_wlc_index,
		 "Experimental Apple BCM4364 AP interface_create v3 WLC index (-1=default, 0/1=request)");''')
anchor = 'static int brcmf_cfg80211_request_ap_if(struct brcmf_if *ifp)'
s = once(s, anchor, r'''static bool kai_v10_exact_device(struct brcmf_if *ifp)
{
	struct device *dev = ifp->drvr->bus_if->dev;
	struct pci_dev *pdev;

	if (!dev || !dev_is_pci(dev))
		return false;
	pdev = to_pci_dev(dev);
	return pdev->vendor == 0x14e4 && pdev->device == 0x4464 &&
	       pdev->subsystem_vendor == 0x106b &&
	       pdev->subsystem_device == 0x07bf && pdev->revision == 0x04 &&
	       !strcmp(ifp->drvr->fwver, "01-68d7ff80");
}

''' + anchor)
a = s.index(anchor)
b = s.index('\n/**', a)
f = s[a:b]
f = once(f, '\t/* interface_create version 1 */', r'''	bool explicit_core = kai_ap_wlc_index != -1;
	bool exact_device = kai_v10_exact_device(ifp);
	u32 apsta = 0;

	/*
	 * No change to normal interface creation. A deliberate request on this
	 * exact firmware skips unsupported v1/v2 attempts and cannot fall back
	 * to an unpinned AP after failure.
	 */
	if (explicit_core) {
		if (!exact_device || kai_ap_wlc_index < 0 ||
		    kai_ap_wlc_index > 1 || ifp->ifidx || ifp->bsscfgidx ||
		    !ifp->vif ||
		    ifp->vif->wdev.iftype != NL80211_IFTYPE_STATION ||
		    !test_bit(BRCMF_VIF_STATUS_CONNECTED, &ifp->vif->sme_state) ||
		    !brcmf_feat_is_enabled(ifp, BRCMF_FEAT_RSDB) ||
		    !kai_bss_stop || kai_bss_start) {
			pr_warn("KAI_RSDB v10 explicit core guard refused index=%d\n",
				kai_ap_wlc_index);
			return -EOPNOTSUPP;
		}
		err = brcmf_fil_iovar_int_get(ifp, "apsta", &apsta);
		pr_info("KAI_RSDB v10 explicit core APSTA ret=%d value=%u\n",
			err, apsta);
		if (err || apsta != 1)
			return err ? err : -EOPNOTSUPP;
		goto kai_v10_query_version;
	}

	/* interface_create version 1 */''')
f = once(f, '\t/* interface_create version 3+ */', 'kai_v10_query_version:\n\t/* interface_create version 3+ */')
f = once(f, '\tswitch (iface_create_ver) {', r'''	if (exact_device)
		pr_info("KAI_RSDB v10 interface_create version=%u requested_core=%d\n",
			iface_create_ver, kai_ap_wlc_index);
	switch (iface_create_ver) {''')
f = once(f, '\t\tbrcmf_set_vif_sta_macaddr(ifp, iface_v3.mac_addr);', r'''		brcmf_set_vif_sta_macaddr(ifp, iface_v3.mac_addr);
		/* Keep len/fixed_len exactly as in the working Linux/vendor path. */
		if (explicit_core) {
			iface_v3.flags |= KAI_V10_WLC_INDEX_USE;
			iface_v3.wlc_index = kai_ap_wlc_index;
		}
		if (exact_device)
			pr_info("KAI_RSDB v10 create v3 request len=%zu ver=%u wire_len=%u fixed_len=%u flags=0x%x iftype=%u wlc_index=%u explicit=%d\n",
				sizeof(iface_v3), iface_v3.ver, iface_v3.len,
				iface_v3.fixed_len, iface_v3.flags, iface_v3.iftype,
				iface_v3.wlc_index, explicit_core);''')
f = once(f, '\t\tif (!err)\n\t\t\tbrcmf_dbg(INFO, "interface created(v3)\\n");', r'''		if (exact_device)
			pr_info("KAI_RSDB v10 create v3 result ret=%d explicit=%d requested_core=%d raw_prefix=%02x%02x%02x%02x\n",
				err, explicit_core, kai_ap_wlc_index,
				((u8 *)&iface_v3)[0], ((u8 *)&iface_v3)[1],
				((u8 *)&iface_v3)[2], ((u8 *)&iface_v3)[3]);
		if (!err)
			brcmf_dbg(INFO, "interface created(v3)\n");''')
f = once(f, '\tif (err) {\n\t\tbrcmf_info("Does not support interface_create (%d)\\n",', r'''	if (explicit_core) {
		if (err)
			pr_warn("KAI_RSDB v10 explicit create failed; no fallback or retry\n");
		return err;
	}

	if (err) {
		brcmf_info("Does not support interface_create (%d)\n",''')
s = s[:a] + f + s[b:]
p.write_text(s)
print("Instrumented V10 default-preserving AP interface_create core request")
