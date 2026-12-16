#!/usr/bin/env python3
"""Layer only the historical V5 BSS-specific stop on validated B2-L6."""
from pathlib import Path
import sys

p = Path(sys.argv[1]) / "cfg80211.c"
s = p.read_text()
def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"Expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

anchor = "static int brcmf_cfg80211_stop_ap(struct wiphy *wiphy,"
s = once(s, anchor, r'''/* V5 shutdown only: do not reset the shared radio for a secondary AP. */
static bool kai_bss_stop;
module_param(kai_bss_stop, bool, 0444);
MODULE_PARM_DESC(kai_bss_stop,
		 "Experimental BCM4364 secondary AP BSS-specific stop (default off)");

static bool kai_l9_secondary_target(struct brcmf_if *ifp)
{
	return kai_bss_stop && kai_l6_apsta_enabled() &&
	       kai_l6_exact_device(ifp) && ifp->ifidx && ifp->bsscfgidx &&
	       ifp->vif && !ifp->vif->mbss &&
	       ifp->vif->wdev.iftype == NL80211_IFTYPE_AP &&
	       brcmf_feat_is_enabled(ifp, BRCMF_FEAT_RSDB);
}

static int kai_l9_stop_secondary(struct brcmf_if *ifp)
{
	struct brcmf_if *sta = ifp->drvr->iflist[0];
	struct brcmf_fil_bss_enable_le req = {
		.bsscfgidx = cpu_to_le32(ifp->bsscfgidx),
		.enable = cpu_to_le32(0),
	};
	u32 apsta = 0;
	int ret;

	/* Do not silently fall back to the destructive global path if
	 * the opt-in secondary stop cannot establish its prerequisites.
	 */
	if (!sta || sta == ifp || !sta->vif ||
	    sta->vif->wdev.iftype != NL80211_IFTYPE_STATION ||
	    ifp->drvr->bus_if->state != BRCMF_BUS_UP) {
		pr_warn("KAI_L9 stop prerequisites missing if=%d bss=%d\n",
			ifp->ifidx, ifp->bsscfgidx);
		return -EBUSY;
	}
	ret = brcmf_fil_iovar_int_get(sta, "apsta", &apsta);
	pr_info("KAI_L9 stop apsta ret=%d value=%u if=%d bss=%d\n",
		ret, apsta, ifp->ifidx, ifp->bsscfgidx);
	if (ret || apsta != 1)
		return ret ? ret : -EBUSY;

	ret = brcmf_fil_iovar_data_set(ifp, "bss", &req, sizeof(req));
	pr_info("KAI_L9 bss disable if=%d bss=%d ret=%d\n",
		ifp->ifidx, ifp->bsscfgidx, ret);
	return ret;
}

''' + anchor)
a = s.index(anchor)
b = s.index("\nstatic s32\nbrcmf_cfg80211_change_beacon", a)
f = s[a:b]
# Keep existing AP key cleanup and common completion, as in historical V5.
# No added UP/DOWN/SET_AP; no start or interface-validation changes.
f = once(f, "\t\t/* First BSS doesn't get a full reset */", r'''		if (kai_l9_secondary_target(ifp)) {
			err = kai_l9_stop_secondary(ifp);
			if (err) {
				bphy_err(drvr, "KAI_L9 BSS stop failed %d\n", err);
				return err;
			}
			brcmf_vif_clear_mgmt_ies(ifp->vif);
			goto kai_l9_stop_done;
		}

		/* First BSS doesn't get a full reset */''')
f = once(f, "\tbrcmf_set_mpc(ifp, 1);", "kai_l9_stop_done:\n\tbrcmf_set_mpc(ifp, 1);")
s = s[:a] + f + s[b:]
p.write_text(s)
print("L9: isolated V5 secondary BSS stop, L6 initialization/restoration retained")
