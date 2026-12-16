#!/usr/bin/env python3
"""Port V4 preinit and V11a primary restoration only, with independent default-off switches."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"Expected one anchor, found {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

p = root / "common.c"
s = p.read_text()
if "#include <linux/pci.h>" not in s:
    s = once(s, "#include <linux/module.h>", "#include <linux/module.h>\n#include <linux/pci.h>")
anchor = "int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)"
s = once(s, anchor, r'''bool kai_l6_exact_device(struct brcmf_if *ifp)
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

/* Experimental Apple BCM4364 APSTA initialization. Default off. */
static bool kai_apsta;
module_param(kai_apsta, bool, 0444);
MODULE_PARM_DESC(kai_apsta, "Experimentally enable APSTA on Apple BCM4364 at firmware initialization");

bool kai_l6_apsta_enabled(void)
{
	return kai_apsta;
}

static void kai_apsta_init(struct brcmf_if *ifp)
{
	u32 before = 0, after = 0;
	int ret, set_ret;

	if (!kai_apsta || ifp->ifidx || ifp->bsscfgidx ||
	    !kai_l6_exact_device(ifp))
		return;

	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &before);
	pr_info("KAI_L6 init apsta before ret=%d raw=0x%x\n", ret, before);
	if (ret || before != 0)
		return;

	set_ret = brcmf_fil_iovar_int_set(ifp, "apsta", 1);
	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &after);
	pr_info("KAI_L6 init apsta set_ret=%d read_ret=%d raw=0x%x\n",
		set_ret, ret, after);
	if (set_ret || ret || after != 1)
		pr_warn("KAI_L6 init APSTA enable not confirmed; continuing existing initialization\n");
}

''' + anchor)
s = once(s, "\t/* set mpc */", "\tkai_apsta_init(ifp);\n\n\t/* set mpc */")
p.write_text(s)

p = root / "common.h"
s = p.read_text()
anchor = "int brcmf_c_preinit_dcmds(struct brcmf_if *ifp);"
s = once(s, anchor, "bool kai_l6_exact_device(struct brcmf_if *ifp);\nbool kai_l6_apsta_enabled(void);\n" + anchor)
p.write_text(s)

p = root / "cfg80211.c"
s = p.read_text()
anchor = "static int brcmf_cfg80211_stop_ap(struct wiphy *wiphy,"
s = once(s, anchor, r'''static bool kai_apsta_restore;
module_param(kai_apsta_restore, bool, 0444);
MODULE_PARM_DESC(kai_apsta_restore,
		 "Experimental Apple BCM4364 primary AP stop APSTA restoration (default off)");

/* Restore only inside the existing successful primary-AP DOWN/UP path. */
static bool kai_l6_primary_stop_eligible(struct brcmf_cfg80211_info *cfg,
					 struct brcmf_if *ifp)
{
	int i;

	if (!kai_apsta_restore || !kai_l6_apsta_enabled() ||
	    !kai_l6_exact_device(ifp) || ifp->ifidx || ifp->bsscfgidx ||
	    !ifp->vif || ifp->vif->mbss ||
	    ifp->vif->wdev.iftype != NL80211_IFTYPE_AP ||
	    !brcmf_feat_is_enabled(ifp, BRCMF_FEAT_RSDB) ||
	    !test_bit(BRCMF_VIF_STATUS_AP_CREATED, &ifp->vif->sme_state) ||
	    test_bit(BRCMF_VIF_STATUS_CONNECTED, &ifp->vif->sme_state) ||
	    test_bit(BRCMF_VIF_STATUS_CONNECTING, &ifp->vif->sme_state) ||
	    test_bit(BRCMF_SCAN_STATUS_BUSY, &cfg->scan_status) ||
	    !list_is_singular(&cfg->vif_list) ||
	    ifp->drvr->iflist[0] != ifp ||
	    ifp->drvr->bus_if->state != BRCMF_BUS_UP)
		return false;
	for (i = 1; i < BRCMF_MAX_IFS; i++)
		if (ifp->drvr->iflist[i])
			return false;
	return true;
}

static bool kai_l6_restore_apsta_down(struct brcmf_if *ifp)
{
	u32 before = 0, after = 0;
	int ret;

	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &before);
	pr_info("KAI_L6 restore down APSTA before ret=%d value=%u\n", ret, before);
	if (ret || before > 1)
		return false;
	if (before == 1)
		return true;
	ret = brcmf_fil_iovar_int_set(ifp, "apsta", 1);
	pr_info("KAI_L6 restore down APSTA SET ret=%d\n", ret);
	if (ret)
		return false;
	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &after);
	pr_info("KAI_L6 restore down APSTA after ret=%d value=%u\n", ret, after);
	return !ret && after == 1;
}

''' + anchor)
a = s.index(anchor)
b = s.index("\nstatic s32\nbrcmf_cfg80211_change_beacon", a)
f = s[a:b]
f = once(f, "\tstruct brcmf_join_params join_params;\n", "\tstruct brcmf_join_params join_params;\n\tbool kai_restore_ok = false, kai_restored = false;\n\tint kai_reg_ret;\n\tu32 kai_after_up = 0;\n")
f = once(f, '\tbrcmf_dbg(TRACE, "Enter\\n");', r'''	brcmf_dbg(TRACE, "Enter\n");
	kai_restore_ok = kai_l6_primary_stop_eligible(cfg, ifp);
	if (kai_apsta_restore && kai_l6_exact_device(ifp) && !ifp->ifidx)
		pr_info("KAI_L6 restore primary stop eligible=%d\n", kai_restore_ok);''')
for msg in ('bphy_err(drvr, "SET SSID error (%d)\\n", err);',
            'bphy_err(drvr, "BRCMF_C_DOWN error %d\\n", err);',
            'bphy_err(drvr, "setting AP mode failed %d\\n", err);'):
    f = once(f, "\t\tif (err < 0)\n\t\t\t"+msg,
             "\t\tif (err < 0) {\n\t\t\tkai_restore_ok = false;\n\t\t\t"+msg+"\n\t\t}")
# Preserve normal return values and existing firmware DOWN/UP sequence.
f = once(f, r'''		brcmf_fil_cmd_int_set(ifp, BRCMF_C_SET_REGULATORY,
				      ifp->vif->is_11d);''', r'''		kai_reg_ret = brcmf_fil_cmd_int_set(ifp, BRCMF_C_SET_REGULATORY,
						    ifp->vif->is_11d);
		if (kai_reg_ret)
			kai_restore_ok = false;
		if (kai_restore_ok && kai_l6_primary_stop_eligible(cfg, ifp)) {
			kai_restored = kai_l6_restore_apsta_down(ifp);
			pr_info("KAI_L6 restore confirmed_down=%d\n", kai_restored);
		}''')
f = once(f, r'''		if (err < 0)
			bphy_err(drvr, "BRCMF_C_UP error %d\n", err);''', r'''		if (err < 0)
			bphy_err(drvr, "BRCMF_C_UP error %d\n", err);
		if (kai_restored && !err) {
			int read_ret = brcmf_fil_iovar_int_get(ifp, "apsta", &kai_after_up);

			pr_info("KAI_L6 restore after normal UP ret=%d value=%u\n",
				read_ret, kai_after_up);
		}''')
s = s[:a] + f + s[b:]
p.write_text(s)
print("L6: V4 initialization and V11a primary restoration only")
