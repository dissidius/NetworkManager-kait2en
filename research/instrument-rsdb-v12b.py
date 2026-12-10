#!/usr/bin/env python3
"""V12b: isolate post-stop scans on disposable named APs; trace association."""
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).with_name("instrument-rsdb-v12a.py")), str(root)], check=True)

def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"V12b expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

def region(s, start, end, fn):
    a = s.index(start)
    b = s.index(end, a + len(start))
    return s[:a] + fn(s[a:b]) + s[b:]

p = root / "cfg80211.h"
s = p.read_text()
s = once(s, "struct brcmf_cfg80211_vif {\n", "struct brcmf_cfg80211_vif {\n\t/* V12b: disposable named secondary AP, successfully stopped. */\n\tbool kai_ap_stopped;\n")
p.write_text(s)

p = root / "cfg80211.c"
s = p.read_text()
s = once(s, "#include <linux/module.h>", r'''#include <linux/module.h>
static bool kai_ap_teardown_guard;
module_param(kai_ap_teardown_guard, bool, 0444);
MODULE_PARM_DESC(kai_ap_teardown_guard,
		 "Experimental one-shot named secondary AP post-stop scan guard (default off)");''')
anchor = "static int brcmf_cfg80211_request_ap_if("
s = once(s, anchor, r'''/* Only disposable V12a test interfaces, not generic APs or STA. */
static bool kai_v12b_disposable_ap(struct brcmf_if *ifp)
{
	return kai_ap_teardown_guard && kai_ap_ifname_policy &&
	       ifp && ifp->ifidx && ifp->bsscfgidx && ifp->vif &&
	       ifp->ndev && kai_v10_exact_device(ifp) &&
	       (!strcmp(ifp->ndev->name, "kai-scc") ||
		!strcmp(ifp->ndev->name, "kai-cross"));
}

static bool kai_v12b_trace_primary(struct brcmf_if *ifp)
{
	return kai_scan_trace && ifp && !ifp->ifidx && !ifp->bsscfgidx &&
	       kai_v10_exact_device(ifp);
}

'''+anchor)

# Mark only after the existing secondary BSS disable has succeeded.
def stop(f):
    return once(f, "\t\t\tbrcmf_vif_clear_mgmt_ies(ifp->vif);\n\t\t\tgoto kai_stop_done;",
                r'''			if (kai_v12b_disposable_ap(ifp)) {
				WRITE_ONCE(ifp->vif->kai_ap_stopped, true);
				pr_info("KAI_LIFE v12b disposable AP stopped if=%d bss=%d\n",
					ifp->ifidx, ifp->bsscfgidx);
			}
			brcmf_vif_clear_mgmt_ies(ifp->vif);
			goto kai_stop_done;''')
s = region(s, "static int brcmf_cfg80211_stop_ap(", "\nstatic s32\nbrcmf_cfg80211_change_beacon", stop)

# These test interfaces are intentionally single-use when guard enabled.
# Reject a new scan on the stopped secondary before touching global scan
# state. Do not fake scan success, abort another interface's scan, or
# restrict scans on a live AP/primary STA. Delete and recreate to reuse.
def scan(f):
    return once(f, '\tkai_v12_scan_log(cfg, vif->ifp, "request", request->n_channels);',
                r'''	kai_v12_scan_log(cfg, vif->ifp, "request", request->n_channels);
	if (kai_v12b_disposable_ap(vif->ifp) &&
	    READ_ONCE(vif->kai_ap_stopped)) {
		kai_v12_scan_log(cfg, vif->ifp, "post-stop-rejected", -EBUSY);
		return -EBUSY;
	}''')
s = region(s, "brcmf_cfg80211_scan(struct wiphy *wiphy, struct cfg80211_scan_request *request)", "\nstatic s32", scan)

# Mark the actual on-wire join selection, not SSID or credentials.
def connect(f):
    f = once(f, '\terr  = brcmf_fil_bsscfg_data_set(ifp, "join", ext_join_params,',
             r'''	if (kai_v12b_trace_primary(ifp))
		pr_info("KAI_LIFE v12b join target=%pM profile=%pM chan_count=%u chanspec=0x%04x\n",
			ext_join_params->assoc_le.bssid, profile->bssid,
			le32_to_cpu(ext_join_params->assoc_le.chanspec_num),
			chanspec);
	err  = brcmf_fil_bsscfg_data_set(ifp, "join", ext_join_params,''')
    f = once(f, "\tkfree(ext_join_params);", r'''	if (kai_v12b_trace_primary(ifp))
		pr_info("KAI_LIFE v12b join result=%d\n", err);
	kfree(ext_join_params);''')
    return f
s = region(s, "brcmf_cfg80211_connect(struct wiphy *wiphy, struct net_device *ndev,", "\nstatic s32\nbrcmf_cfg80211_disconnect", connect)

def result(f):
    return once(f, "\t\tcfg80211_connect_done(ndev, &conn_params, GFP_KERNEL);",
                r'''		if (kai_v12b_trace_primary(ifp))
			pr_info("KAI_LIFE v12b connect-done completed=%d status=%u event=%u fwstatus=%u fwreason=%u event_addr=%pM reported_bssid=%pM\n",
				completed, conn_params.status, e->event_code,
				e->status, e->reason, e->addr, profile->bssid);
		cfg80211_connect_done(ndev, &conn_params, GFP_KERNEL);''')
s = region(s, "brcmf_bss_connect_done(struct brcmf_cfg80211_info *cfg,", "\nstatic s32\nbrcmf_notify_connect_status_ap", result)

p.write_text(s)
print("V12b: one-shot post-stop scan guard and primary join/report diagnostics")
