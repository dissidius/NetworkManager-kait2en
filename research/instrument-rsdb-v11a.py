#!/usr/bin/env python3
"""V11a: restore APSTA during the existing primary-AP shutdown DOWN/UP window."""
from pathlib import Path
import subprocess
import sys

root=Path(sys.argv[1])
subprocess.run([sys.executable,str(Path(__file__).with_name("instrument-rsdb-v10.py")),str(root)],check=True)

def once(s, old, new):
    if s.count(old)!=1:
        raise RuntimeError(f"V11a expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old,new,1)

p=root/"common.c"
s=p.read_text()
s=once(s,"static void kai_apsta_init(struct brcmf_if *ifp)",r'''bool kai_v11_apsta_enabled(void)
{
	return kai_apsta;
}

static void kai_apsta_init(struct brcmf_if *ifp)''')
p.write_text(s)
p=root/"common.h"
s=p.read_text()
s=once(s,"int brcmf_c_preinit_dcmds(struct brcmf_if *ifp);",
       "bool kai_v11_apsta_enabled(void);\nint brcmf_c_preinit_dcmds(struct brcmf_if *ifp);")
p.write_text(s)

p=root/"cfg80211.c"
s=p.read_text()
s=once(s,"#include <linux/module.h>",r'''#include <linux/module.h>
static bool kai_apsta_restore;
module_param(kai_apsta_restore, bool, 0444);
MODULE_PARM_DESC(kai_apsta_restore,
		 "Experimental Apple BCM4364 primary AP stop APSTA restoration (default off)");''')
anchor="static int brcmf_cfg80211_stop_ap(struct wiphy *wiphy,"
s=once(s,anchor,r'''/* Restore only inside the existing successful primary-AP DOWN/UP path. */
static bool kai_v11_primary_stop_eligible(struct brcmf_cfg80211_info *cfg,
					 struct brcmf_if *ifp)
{
	int i;

	if (!kai_apsta_restore || !kai_v11_apsta_enabled() ||
	    !kai_v10_exact_device(ifp) || ifp->ifidx || ifp->bsscfgidx ||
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

static bool kai_v11_restore_apsta_down(struct brcmf_if *ifp)
{
	u32 before = 0, after = 0;
	int ret;

	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &before);
	pr_info("KAI_RSDB v11a down APSTA before ret=%d value=%u\n", ret, before);
	if (ret || before > 1)
		return false;
	if (before == 1)
		return true;
	ret = brcmf_fil_iovar_int_set(ifp, "apsta", 1);
	pr_info("KAI_RSDB v11a down APSTA SET ret=%d\n", ret);
	if (ret)
		return false;
	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &after);
	pr_info("KAI_RSDB v11a down APSTA after ret=%d value=%u\n", ret, after);
	return !ret && after == 1;
}

'''+anchor)
a=s.index(anchor)
b=s.index("\nstatic s32\nbrcmf_cfg80211_change_beacon",a)
f=s[a:b]
f=once(f,"\tbool kai_stop = false;",r'''	bool kai_stop = false;
	bool kai_restore_ok = false, kai_restored = false;
	int kai_reg_ret;
	u32 kai_after_up = 0;''')
f=once(f,'\tkai_rsdb_snapshot(ifp, "stop-entry");',r'''	kai_rsdb_snapshot(ifp, "stop-entry");
	kai_restore_ok = kai_v11_primary_stop_eligible(cfg, ifp);
	if (kai_apsta_restore && kai_v10_exact_device(ifp) && !ifp->ifidx)
		pr_info("KAI_RSDB v11a primary stop eligible=%d\n", kai_restore_ok);''')
# The existing stop code logs errors but overwrites err. Track only success
# of the relevant teardown operations, without changing legacy return values.
for command in ["SET SSID", "BRCMF_C_DOWN", "setting AP mode"]:
    # These three messages have exact upstream anchors.
    anchors={"SET SSID":'bphy_err(drvr, "SET SSID error (%d)\\n", err);',
             "BRCMF_C_DOWN":'bphy_err(drvr, "BRCMF_C_DOWN error %d\\n", err);',
             "setting AP mode":'bphy_err(drvr, "setting AP mode failed %d\\n", err);'}
    msg=anchors[command]
    f=once(f,"\t\tif (err < 0)\n\t\t\t"+msg,
           "\t\tif (err < 0) {\n\t\t\tkai_restore_ok = false;\n\t\t\t"+msg+"\n\t\t}")
f=once(f,r'''		brcmf_fil_cmd_int_set(ifp, BRCMF_C_SET_REGULATORY,
				      ifp->vif->is_11d);''',r'''		kai_reg_ret = brcmf_fil_cmd_int_set(ifp, BRCMF_C_SET_REGULATORY,
						    ifp->vif->is_11d);
		if (kai_reg_ret)
			kai_restore_ok = false;
		if (kai_restore_ok && kai_v11_primary_stop_eligible(cfg, ifp)) {
			kai_restored = kai_v11_restore_apsta_down(ifp);
			pr_info("KAI_RSDB v11a restore confirmed_down=%d\n", kai_restored);
		}''')
f=once(f,r'''		if (err < 0)
			bphy_err(drvr, "BRCMF_C_UP error %d\n", err);''',r'''		if (err < 0)
			bphy_err(drvr, "BRCMF_C_UP error %d\n", err);
		if (kai_restored && !err) {
			int read_ret = brcmf_fil_iovar_int_get(ifp, "apsta", &kai_after_up);

			pr_info("KAI_RSDB v11a after normal UP ret=%d value=%u\n",
				read_ret, kai_after_up);
		}''')
s=s[:a]+f+s[b:]
p.write_text(s)
print("Instrumented V11a opt-in primary APSTA restoration")
