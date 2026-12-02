#!/usr/bin/env python3
"""Fail-closed diagnostics: allowlisted scalar reads and metadata, no added firmware writes."""
import pathlib
import re
import sys

p = pathlib.Path(sys.argv[1]) / "fwil.c"
old = p.read_text()
s = old

def insert_before_return(name, code, anchor="return err;"):
    global s
    m = re.search(r"(?m)^" + name + r"\s*\([^;]*?\)\s*\{", s)
    if not m:
        raise SystemExit("Missing function: " + name)
    end = re.search(r"(?m)^}", s[m.end():])
    if not end:
        raise SystemExit("Missing function end: " + name)
    a, b = m.end(), m.end() + end.start()
    body = s[a:b]
    key = "\t" + anchor
    if body.count(key) != 1:
        raise SystemExit("Ambiguous anchor: " + name)
    s = s[:a] + body.replace(key, code + "\n" + key, 1) + s[b:]

# Use the existing firmware transactions only. No raw buffers; lifecycle readbacks are added below.
insert_before_return("brcmf_fil_cmd_data", r'''
	/* KAI RSDB diagnostic: only radio/AP lifecycle commands. */
	if (cmd == BRCMF_C_UP || cmd == BRCMF_C_DOWN ||
	    cmd == BRCMF_C_SET_AP || cmd == BRCMF_C_SET_SSID ||
	    cmd == BRCMF_C_DISASSOC || cmd == BRCMF_C_SET_INFRA ||
	    cmd == BRCMF_C_SET_REGULATORY || cmd == BRCMF_C_SET_BCNPRD ||
	    cmd == BRCMF_C_SET_DTIMPRD)
		pr_info("KAI_RSDB cmd if=%d bss=%d cmd=%u set=%d ret=%d fwerr=%d\n",
			ifp->ifidx, ifp->bsscfgidx, cmd, set, err, fwerr);
''', "if (ifp->fwil_fwerr)")
# Log named operations on both normal and bsscfg paths. Only scalar channel/
# mode values; treat a four-byte RSDB reply as raw, not decoded ABI.
for scope in ("iovar", "bsscfg"):
    for direction in ("set", "get"):
        code = r'''
	if (!strcmp(name, "chanspec") || !strcmp(name, "apsta") ||
	    !strcmp(name, "rsdb_mode") || !strcmp(name, "bss") ||
	    !strcmp(name, "interface_create") || !strcmp(name, "interface_remove") ||
	    !strcmp(name, "ssid") || !strcmp(name, "join")) {
		pr_info("KAI_RSDB SCOPE DIRECTION if=%d bss=%d name=%s len=%u ret=%d\n",
			ifp->ifidx, ifp->bsscfgidx, name, len, err);
		if (!err && data && len == sizeof(__le32) &&
		    (!strcmp(name, "chanspec") || !strcmp(name, "apsta") ||
		     !strcmp(name, "rsdb_mode"))) {
			__le32 scalar;
			memcpy(&scalar, data, sizeof(scalar));
			pr_info("KAI_RSDB SCOPE DIRECTION if=%d bss=%d name=%s value=0x%x\n",
				ifp->ifidx, ifp->bsscfgidx, name, le32_to_cpu(scalar));
		}
	}
'''.replace("SCOPE", scope).replace("DIRECTION", direction)
        insert_before_return("brcmf_fil_" + scope + "_data_" + direction, code)

p.write_text(s)
print("Instrumented existing firmware transactions in", p)


# Extra read-only state snapshots at existing sleepable AP lifecycle sites.
# Keep the queries bounded and avoid event callbacks/firmware command locks.
p = p.parent / "cfg80211.c"
s = p.read_text()

def bounds(name):
    m = re.search(r"(?m)^" + name + r"\s*\([^;]*?\)\s*\{", s)
    if not m:
        # Some kernel versions put the return type on the same line.
        m = re.search(r"(?m)^static [^\n]+ " + name + r"\s*\([^;]*?\)\s*\{", s)
    if not m:
        raise SystemExit("Missing lifecycle function: " + name)
    end = re.search(r"(?m)^}", s[m.end():])
    if not end:
        raise SystemExit("Missing lifecycle end: " + name)
    return m.start(), m.end(), m.end() + end.start()

def within(name, anchor, replacement):
    global s
    _, a, b = bounds(name)
    body = s[a:b]
    if body.count(anchor) != 1:
        raise SystemExit("Ambiguous lifecycle anchor: " + name + " " + repr(anchor))
    s = s[:a] + body.replace(anchor, replacement, 1) + s[b:]

helper = r'''
/* KAI_RSDB v3: scalar firmware readbacks only; mode word is intentionally raw. */
static void kai_rsdb_snapshot(struct brcmf_if *ifp, const char *stage)
{
	struct brcmf_if *sta;
	u32 val;
	int i, ret;
	const char * const names[] = { "rsdb_mode", "apsta", "chanspec" };

	if (ifp->ifidx == 0 || ifp->vif->wdev.iftype != NL80211_IFTYPE_AP ||
	    !brcmf_feat_is_enabled(ifp, BRCMF_FEAT_RSDB))
		return;

	sta = ifp->drvr->iflist[0];
	if (!sta || sta == ifp)
		return;

	pr_info("KAI_RSDB snapshot stage=%s ap_if=%d ap_bss=%d sta_connected=%d\n",
		stage, ifp->ifidx, ifp->bsscfgidx,
		sta->vif ? (int)test_bit(BRCMF_VIF_STATUS_CONNECTED,
					 &sta->vif->sme_state) : -1);

	for (i = 0; i < ARRAY_SIZE(names); i++) {
		val = 0;
		ret = brcmf_fil_iovar_int_get(sta, names[i], &val);
		pr_info("KAI_RSDB state stage=%s if=%d bss=%d name=%s ret=%d raw=0x%x\n",
			stage, sta->ifidx, sta->bsscfgidx, names[i], ret, ret ? 0 : val);
	}
	val = 0;
	ret = brcmf_fil_iovar_int_get(ifp, "chanspec", &val);
	pr_info("KAI_RSDB state stage=%s if=%d bss=%d name=chanspec ret=%d raw=0x%x\n",
		stage, ifp->ifidx, ifp->bsscfgidx, ret, ret ? 0 : val);
}

'''
# Place before the full declaration, regardless of return-type line wrapping.
a, _, _ = bounds("brcmf_cfg80211_start_ap")
decl = s.rfind("\nstatic ", 0, a + 1) + 1
if s[a:].startswith("static "):
    decl = a
if decl < 1 or s[decl:a].count("\n") > 2:
    raise SystemExit("Could not locate start_ap declaration")
s = s[:decl] + helper + s[decl:]
start = "brcmf_cfg80211_start_ap"
stop = "brcmf_cfg80211_stop_ap"
within(start, "\tmbss = ifp->vif->mbss;", "\tmbss = ifp->vif->mbss;\n\tkai_rsdb_snapshot(ifp, \"start-entry\");")
within(start, "\t\terr = brcmf_fil_cmd_int_set(ifp, BRCMF_C_UP, 1);",
       "\t\tkai_rsdb_snapshot(ifp, \"start-before-up\");\n\t\terr = brcmf_fil_cmd_int_set(ifp, BRCMF_C_UP, 1);")
within(start, "\treturn err;", "\tkai_rsdb_snapshot(ifp, \"start-exit\");\n\treturn err;")
within(stop, '\tbrcmf_dbg(TRACE, "Enter\\n");', '\tbrcmf_dbg(TRACE, "Enter\\n");\n\tkai_rsdb_snapshot(ifp, "stop-entry");')
# Exact indentation excludes the separate MBSS branch.
within(stop, "\n\t\terr = brcmf_fil_cmd_int_set(ifp, BRCMF_C_DOWN, 1);",
       "\n\t\tkai_rsdb_snapshot(ifp, \"stop-before-down\");\n\t\terr = brcmf_fil_cmd_int_set(ifp, BRCMF_C_DOWN, 1);")
within(stop, "\n\treturn err;", "\n\tkai_rsdb_snapshot(ifp, \"stop-exit\");\n\treturn err;")

# Capture event metadata without the verbose event payload dump.
event = "brcmf_notify_connect_status"
within(event, "\ts32 err = 0;", r'''	s32 err = 0;

	if (e->event_code == BRCMF_E_LINK ||
	    e->event_code == BRCMF_E_DEAUTH ||
	    e->event_code == BRCMF_E_DEAUTH_IND ||
	    e->event_code == BRCMF_E_DISASSOC_IND ||
	    e->event_code == BRCMF_E_ASSOC_IND ||
	    e->event_code == BRCMF_E_REASSOC_IND ||
	    e->event_code == BRCMF_E_AUTH_IND)
		pr_info("KAI_RSDB event if=%d bss=%d code=%u flags=%u status=%u reason=%u\n",
			ifp->ifidx, ifp->bsscfgidx, e->event_code,
			e->flags, e->status, e->reason);''')
p.write_text(s)
print("Instrumented bounded AP lifecycle snapshots and event metadata in", p)


# v4: one opt-in firmware initialization experiment; no other behavior changes.
p = p.parent / "common.c"
s = p.read_text()

def v4_once(old, new):
    global s
    if s.count(old) != 1:
        raise SystemExit("Missing/ambiguous v4 common.c anchor: " + repr(old))
    s = s.replace(old, new, 1)

v4_once('#include <linux/module.h>', '#include <linux/module.h>\n#include <linux/pci.h>')
anchor = 'int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)'
helper = r"""
/* Experimental Apple BCM4364 APSTA initialization. Default off. */
static bool kai_apsta;
module_param(kai_apsta, bool, 0444);
MODULE_PARM_DESC(kai_apsta, "Experimentally enable APSTA on Apple BCM4364 at firmware initialization");

static void kai_apsta_init(struct brcmf_if *ifp)
{
	struct device *dev = ifp->drvr->bus_if->dev;
	struct pci_dev *pdev;
	u32 before = 0, after = 0;
	int ret, set_ret;

	if (!kai_apsta || ifp->ifidx != 0 || !dev || !dev_is_pci(dev))
		return;
	pdev = to_pci_dev(dev);
	if (pdev->vendor != 0x14e4 || pdev->device != 0x4464 ||
	    pdev->subsystem_vendor != 0x106b || pdev->subsystem_device != 0x07bf)
		return;

	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &before);
	pr_info("KAI_RSDB v4 apsta before ret=%d raw=0x%x\n", ret, before);
	if (ret || before != 0)
		return;

	set_ret = brcmf_fil_iovar_int_set(ifp, "apsta", 1);
	ret = brcmf_fil_iovar_int_get(ifp, "apsta", &after);
	pr_info("KAI_RSDB v4 apsta set_ret=%d read_ret=%d raw=0x%x\n",
		set_ret, ret, after);
	if (set_ret || ret || after != 1)
		pr_warn("KAI_RSDB v4 APSTA enable not confirmed; continuing existing initialization\n");
}

"""
v4_once(anchor, helper + anchor)
anchor = '\t/* set mpc */'
v4_once(anchor, '\tkai_apsta_init(ifp);\n\n' + anchor)
p.write_text(s)
print("Instrumented opt-in v4 APSTA initialization in", p)
