#!/usr/bin/env python3
"""Apply to the B2-L9 brcmfmac source tree in CI."""
from pathlib import Path
import sys

def once(s, before, after):
    if s.count(before) != 1:
        raise RuntimeError("Unexpected source layout for " + repr(before))
    return s.replace(before, after, 1)

p = Path(sys.argv[1]) / 'cfg80211.c'
s = p.read_text()
anchor = 'static int brcmf_cfg80211_request_ap_if(struct brcmf_if *ifp)'
# Move the L9 variable declaration earlier without duplicating the parameter.
s = once(s, 'static bool kai_bss_stop;\nmodule_param(kai_bss_stop, bool, 0444);',
         'module_param(kai_bss_stop, bool, 0444);')
a = s.index(anchor)
b = s.index('\n}', a) + 2
f = s[a:b]
f = once(f, anchor, r'''static bool kai_bss_stop;
static bool kai_l10_cross;
module_param(kai_l10_cross, bool, 0444);
MODULE_PARM_DESC(kai_l10_cross,
                 "Experimental kai-cross AP WLC 1 request on qualified BCM4364 (off by default)");

static int brcmf_cfg80211_request_ap_if(struct brcmf_if *ifp,
                                         const char *name)''')
f = once(f, '\t/* interface_create version 1 */',r'''	bool cross = name && !strcmp(name, "kai-cross");
	u32 apsta = 0;

	/* Reserve only this test name. Never silently try a default AP for it. */
	if (cross) {
		if (!kai_l10_cross || !kai_bss_stop || !kai_l6_apsta_enabled() ||
		    !kai_l6_exact_device(ifp) || ifp->ifidx || ifp->bsscfgidx ||
		    !ifp->vif || ifp->drvr->bus_if->state != BRCMF_BUS_UP ||
		    ifp->vif->wdev.iftype != NL80211_IFTYPE_STATION ||
		    !test_bit(BRCMF_VIF_STATUS_CONNECTED, &ifp->vif->sme_state) ||
		    !brcmf_feat_is_enabled(ifp, BRCMF_FEAT_RSDB)) {
			pr_warn("KAI_L10 kai-cross guard refused\n");
			return -EOPNOTSUPP;
		}
		err = brcmf_fil_iovar_int_get(ifp, "apsta", &apsta);
		pr_info("KAI_L10 apsta ret=%d raw=%u\n", err, apsta);
		if (err || apsta != 1)
			return err ? err : -EOPNOTSUPP;
		goto kai_l10_version;
	}

	/* interface_create version 1 */''')
f = once(f, '\t/* interface_create version 3+ */',
         'kai_l10_version:\n\t/* interface_create version 3+ */')
f = once(f, '\tswitch (iface_create_ver) {', r'''	if (cross)
		pr_info("KAI_L10 interface_create version=%u\n", iface_create_ver);
	switch (iface_create_ver) {''')
mac = '\t\tbrcmf_set_vif_sta_macaddr(ifp, iface_v3.mac_addr);'
f = once(f, mac, mac + r'''
		if (cross) {
			/* Historical V10 explicit WLC flag and index. */
			iface_v3.flags |= 0x4;
			iface_v3.wlc_index = 1;
			pr_info("KAI_L10 request v3 WLC=1 flags=0x%x\n",
				(unsigned int)iface_v3.flags);
		}''')
fallback = '\tif (err) {\n\t\tbrcmf_info("Does not support interface_create'
f = once(f, fallback, r'''	if (cross) {
		pr_info("KAI_L10 WLC=1 request ret=%d fallback=disabled\n", err);
		return err;
	}

''' + fallback)
s = s[:a] + f + s[b:]
s = once(s, "err = brcmf_cfg80211_request_ap_if(ifp);",
         "err = brcmf_cfg80211_request_ap_if(ifp, name);")
p.write_text(s)
