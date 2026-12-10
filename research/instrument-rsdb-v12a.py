#!/usr/bin/env python3
"""V12a: opt-in creation-time AP name hints and passive scan lifecycle tracing.

Layer only on V11a. The name hints are a research ABI, not an automatic
channel selection mechanism. The caller must select the correct chandef.
"""
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).with_name("instrument-rsdb-v11a.py")), str(root)], check=True)

def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"V12a expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

def edit_region(s, start, end, fn):
    a = s.index(start)
    b = s.index(end, a + len(start))
    return s[:a] + fn(s[a:b]) + s[b:]

p = root / "cfg80211.c"
s = p.read_text()
s = once(s, "#include <linux/module.h>", r'''#include <linux/module.h>
static bool kai_ap_ifname_policy;
module_param(kai_ap_ifname_policy, bool, 0444);
MODULE_PARM_DESC(kai_ap_ifname_policy,
		 "Experimental exact BCM4364 AP creation hints kai-scc/kai-cross (default off)");
static bool kai_scan_trace;
module_param(kai_scan_trace, bool, 0444);
MODULE_PARM_DESC(kai_scan_trace,
		 "Experimental exact BCM4364 scan lifecycle diagnostics (default off)");''')

# Share the exact PCI/FWID predicate with tracing; no firmware transaction.
s = once(s, r'''static bool kai_v10_exact_device(struct brcmf_if *ifp)
{
	struct device *dev = ifp->drvr->bus_if->dev;''', r'''static bool kai_v12_exact_drvr(struct brcmf_pub *drvr)
{
	struct device *dev = drvr->bus_if->dev;''')
s = once(s, r'''!strcmp(ifp->drvr->fwver, "01-68d7ff80");
}''', r'''!strcmp(drvr->fwver, "01-68d7ff80");
}

static bool kai_v10_exact_device(struct brcmf_if *ifp)
{
	return kai_v12_exact_drvr(ifp->drvr);
}

/*
 * Observe host scan state only. Never dereference the saved scan owner:
 * removal and completion may race. No new iovars, scan aborts or retries.
 * Owner classification is a point-in-time diagnostic, not synchronization.
 */
static void kai_v12_scan_log(struct brcmf_cfg80211_info *cfg,
			    struct brcmf_if *ifp, const char *stage, int detail)
{
	struct brcmf_if *owner;
	const char *owner_kind;

	if (!kai_scan_trace || !cfg || !cfg->pub || !cfg->pub->bus_if ||
	    !kai_v12_exact_drvr(cfg->pub))
		return;

	owner = READ_ONCE(cfg->escan_info.ifp);
	if (!owner)
		owner_kind = "none";
	else if (owner == READ_ONCE(cfg->pub->iflist[0]))
		owner_kind = "primary";
	else if (owner == ifp)
		owner_kind = "current";
	else
		owner_kind = "other";

	pr_info("KAI_SCAN v12a stage=%s detail=%d ifidx=%d bsscfg=%d owner=%s owner_match=%d status=0x%lx request=%d internal=0x%x\n",
		stage, detail, ifp ? ifp->ifidx : -1,
		ifp ? ifp->bsscfgidx : -1, owner_kind,
		!!ifp && owner == ifp, READ_ONCE(cfg->scan_status),
		!!READ_ONCE(cfg->scan_request),
		(u32)READ_ONCE(cfg->int_escan_map));
}''')

# The requested interface name is known before firmware interface_create.
# It is an explicit hint from the privileged interface creator, not a claim
# that the future AP chandef has been validated.
def allocation(f):
    f = f.replace("kai_ap_wlc_index", "requested_core")
    f = once(f, "static int brcmf_cfg80211_request_ap_if(struct brcmf_if *ifp)",
             "static int brcmf_cfg80211_request_ap_if(struct brcmf_if *ifp,\n\t\t\t\t\t\tconst char *name)")
    f = once(f, "\tbool explicit_core = requested_core != -1;",
             "\tint requested_core = kai_ap_wlc_index;\n\tbool explicit_core, named_request = false;")
    f = once(f, "\tu32 apsta = 0;", r'''	u32 apsta = 0;

	if (kai_ap_ifname_policy && exact_device) {
		if (!strcmp(name, "kai-scc")) {
			requested_core = -1;
			named_request = true;
		} else if (!strcmp(name, "kai-cross")) {
			requested_core = 1;
			named_request = true;
		}
	}
	explicit_core = requested_core != -1;
	if (named_request)
		pr_info("KAI_RSDB v12a named allocation name=%s requested_core=%d\n",
			name, requested_core);''')
    f = once(f, "\tif (explicit_core) {\n\t\tif (!exact_device || requested_core < 0 ||",
             "\tif (explicit_core || named_request) {\n\t\tif (!exact_device || requested_core < -1 ||")
    f = once(f, "\t\tgoto kai_v10_query_version;", "\t\tif (explicit_core)\n\t\t\tgoto kai_v10_query_version;")
    # Preserve original v1/v2/v3 behavior for default allocation and the
    # original explicit request guard/no-fallback behavior for WLC 1.
    return f

s = edit_region(s, "static int brcmf_cfg80211_request_ap_if(struct brcmf_if *ifp)", "\n/**", allocation)
s = once(s, "err = brcmf_cfg80211_request_ap_if(ifp);", "err = brcmf_cfg80211_request_ap_if(ifp, name);")

# Trace request, submitted firmware response and local failure.
def scan(f):
    f = once(f, "\tvif = container_of(request->wdev, struct brcmf_cfg80211_vif, wdev);",
             "\tvif = container_of(request->wdev, struct brcmf_cfg80211_vif, wdev);\n\tkai_v12_scan_log(cfg, vif->ifp, \"request\", request->n_channels);")
    f = once(f, "\terr = brcmf_do_escan(vif->ifp, request);",
             "\terr = brcmf_do_escan(vif->ifp, request);\n\tkai_v12_scan_log(cfg, vif->ifp, \"submit-result\", err);")
    f = once(f, "scan_out:\n", "scan_out:\n\tkai_v12_scan_log(cfg, vif->ifp, \"request-failed\", err);\n")
    return f
s = edit_region(s, "brcmf_cfg80211_scan(struct wiphy *wiphy, struct cfg80211_scan_request *request)", "\nstatic s32", scan)

def complete(f):
    f = once(f, "\tscan_request = cfg->scan_request;",
             "\tkai_v12_scan_log(cfg, ifp, \"complete-enter\", (aborted ? 1 : 0) | (fw_abort ? 2 : 0));\n\tscan_request = cfg->scan_request;")
    f = once(f, "\treturn err;", "\tkai_v12_scan_log(cfg, ifp, \"complete-exit\", err);\n\treturn err;")
    return f
s = edit_region(s, "s32 brcmf_notify_escan_complete(", "\nstatic int", complete)

def remove(f):
    return once(f, "\tif (ndev) {",
                "\tif (ndev) {\n\t\tkai_v12_scan_log(cfg, netdev_priv(ndev), \"delete-interface\", 0);")
s = edit_region(s, "int brcmf_cfg80211_del_iface(", "\nstatic", remove)

def abort(f):
    return once(f, "\tset_bit(BRCMF_SCAN_STATUS_ABORT, &cfg->scan_status);",
                "\tkai_v12_scan_log(cfg, NULL, \"abort-enter\", 0);\n\tset_bit(BRCMF_SCAN_STATUS_ABORT, &cfg->scan_status);")
s = edit_region(s, "void brcmf_abort_scanning(", "\nstatic void", abort)

def timeout(f):
    return once(f, "\tbrcmf_inform_bss(cfg);",
                "\tkai_v12_scan_log(cfg, NULL, \"timeout-worker\", 0);\n\tbrcmf_inform_bss(cfg);")
s = edit_region(s, "static void brcmf_cfg80211_escan_timeout_worker(", "\nstatic void", timeout)

def event(f):
    return once(f, "\tstatus = e->status;", r'''	status = e->status;
	if (status != BRCMF_E_STATUS_PARTIAL)
		kai_v12_scan_log(cfg, ifp, "firmware-terminal-event", status);''')
s = edit_region(s, "brcmf_cfg80211_escan_handler(struct brcmf_if *ifp,", "\nstatic void brcmf_init_escan", event)

p.write_text(s)
print("V12a: installed opt-in per-creation name hints and passive scan tracing")
