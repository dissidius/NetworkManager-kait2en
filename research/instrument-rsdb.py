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


# V5: retain the v4 initialization and add separate AP lifecycle experiments.
p = p.parent / "cfg80211.c"
s = p.read_text()
if '#include <linux/pci.h>' not in s:
    v4_once('#include <linux/module.h>', '#include <linux/module.h>\n#include <linux/pci.h>')

helper = r"""
/* Experimental secondary AP lifecycle on the exact Apple BCM4364 only.
 * 0: legacy, 1: omit UP, 2: omit UP and activate using BSS-specific SSID/enable.
 * Stop is separately selectable. No regulatory or interface validation bypass.
 */
static uint kai_bss_start;
module_param(kai_bss_start, uint, 0444);
MODULE_PARM_DESC(kai_bss_start, "BCM4364 APSTA secondary AP startup experiment (0=legacy, 1=no UP, 2=BSS activation)");
static bool kai_bss_stop;
module_param(kai_bss_stop, bool, 0444);
MODULE_PARM_DESC(kai_bss_stop, "BCM4364 APSTA secondary AP BSS-specific shutdown experiment");

static bool kai_v5_eligible(struct brcmf_if *ifp)
{
	struct device *dev = ifp->drvr->bus_if->dev;
	struct pci_dev *pdev;
	struct brcmf_if *sta;
	u32 apsta = 0;
	int ret;

	if (!ifp->ifidx || !ifp->bsscfgidx ||
	    ifp->vif->mbss || ifp->vif->wdev.iftype != NL80211_IFTYPE_AP ||
	    !brcmf_feat_is_enabled(ifp, BRCMF_FEAT_RSDB) ||
	    !dev || !dev_is_pci(dev))
		return false;
	pdev = to_pci_dev(dev);
	if (pdev->vendor != 0x14e4 || pdev->device != 0x4464 ||
	    pdev->subsystem_vendor != 0x106b || pdev->subsystem_device != 0x07bf)
		return false;
	sta = ifp->drvr->iflist[0];
	if (!sta || sta == ifp || !sta->vif ||
	    sta->vif->wdev.iftype != NL80211_IFTYPE_STATION)
		return false;
	ret = brcmf_fil_iovar_int_get(sta, "apsta", &apsta);
	pr_info("KAI_RSDB v5 eligibility if=%d ret=%d apsta=0x%x\n",
		ifp->ifidx, ret, apsta);
	return !ret && apsta == 1;
}

static int kai_v5_bss_enable(struct brcmf_if *ifp, bool enable)
{
	struct brcmf_fil_bss_enable_le req = {
		.bsscfgidx = cpu_to_le32(ifp->bsscfgidx),
		.enable = cpu_to_le32(enable),
	};
	int ret;

	ret = brcmf_fil_iovar_data_set(ifp, "bss", &req, sizeof(req));
	pr_info("KAI_RSDB v5 bss if=%d bss=%d enable=%d ret=%d\n",
		ifp->ifidx, ifp->bsscfgidx, enable, ret);
	return ret;
}

"""
v4_once('/* KAI_RSDB v3: scalar firmware readbacks only; mode word is intentionally raw. */',
        helper + '/* KAI_RSDB v3: scalar firmware readbacks only; mode word is intentionally raw. */')
within(start, '\tbool closednet;', '\tbool closednet;\n\tunsigned int kai_mode = 0;\n\tbool kai_bss_attempted = false;')
within(start, '\tkai_rsdb_snapshot(ifp, "start-entry");', r'''
	kai_rsdb_snapshot(ifp, "start-entry");
	if (kai_bss_start && kai_bss_start <= 2 && kai_v5_eligible(ifp))
		kai_mode = kai_bss_start;
	if (kai_bss_start)
		pr_info("KAI_RSDB v5 start requested=%u effective=%u if=%d\n",
			kai_bss_start, kai_mode, ifp->ifidx);''')
within(start, '\t\terr = brcmf_fil_cmd_int_set(ifp, BRCMF_C_UP, 1);', r'''
		if (!kai_mode) {
			err = brcmf_fil_cmd_int_set(ifp, BRCMF_C_UP, 1);
		} else {
			err = 0;
			pr_info("KAI_RSDB v5 skipping legacy UP if=%d\n", ifp->ifidx);
		}
		kai_rsdb_snapshot(ifp, kai_mode ? "start-up-skipped" : "start-after-up");''')
# The existing AP security and key configuration is kept verbatim.
within(start, '\t\t/* create softap */\n\t\terr = brcmf_fil_cmd_data_set(ifp, BRCMF_C_SET_SSID,\n\t\t\t\t\t     &join_params, sizeof(join_params));', r'''
		/* Keep the legacy SET_SSID for mode 0/1; mode 2 uses the BSS
		 * activation API already used by the driver's P2P GO path.
		 */
		kai_rsdb_snapshot(ifp, "start-before-ssid");
		if (kai_mode == 2) {
			err = brcmf_fil_bsscfg_data_set(ifp, "ssid", &ssid_le,
						       sizeof(ssid_le));
			kai_rsdb_snapshot(ifp, "start-after-bss-ssid");
			if (err)
				goto exit;
			kai_bss_attempted = true;
			err = kai_v5_bss_enable(ifp, true);
			kai_rsdb_snapshot(ifp, "start-after-bss-enable");
		} else {
			err = brcmf_fil_cmd_data_set(ifp, BRCMF_C_SET_SSID,
						     &join_params, sizeof(join_params));
			kai_rsdb_snapshot(ifp, "start-after-ssid");
		}''')
within(start, '\nexit:\n', '\nexit:\n\tif (err && kai_bss_attempted)\n\t\t(void)kai_v5_bss_enable(ifp, false);\n')
within(stop, '\tstruct brcmf_join_params join_params;', '\tstruct brcmf_join_params join_params;\n\tbool kai_stop = false;')
within(stop, '\tkai_rsdb_snapshot(ifp, "stop-entry");', r'''
	kai_rsdb_snapshot(ifp, "stop-entry");
	if (kai_bss_stop && kai_v5_eligible(ifp))
		kai_stop = true;
	if (kai_bss_stop)
		pr_info("KAI_RSDB v5 stop requested=1 effective=%d if=%d\n",
			kai_stop, ifp->ifidx);''')
# Keep the existing firmware-key cleanup, then disable only the secondary BSS.
within(stop, '\t\t/* First BSS doesn\'t get a full reset */', r'''
		if (kai_stop) {
			err = kai_v5_bss_enable(ifp, false);
			kai_rsdb_snapshot(ifp, "stop-after-bss-disable");
			if (err) {
				bphy_err(drvr, "KAI_RSDB v5 BSS disable failed %d\n", err);
				return err;
			}
			brcmf_vif_clear_mgmt_ies(ifp->vif);
			goto kai_stop_done;
		}

		/* First BSS doesn't get a full reset */''')
within(stop, '\tbrcmf_set_mpc(ifp, 1);', 'kai_stop_done:\n\tbrcmf_set_mpc(ifp, 1);')
# Observe rejected transitions; do not bypass cfg80211 combination checks.
within("brcmf_cfg80211_change_iface",
       '\t\tbphy_err(drvr, "iface validation failed: err=%d\\n", err);',
       '\t\tbphy_err(drvr, "iface validation failed: err=%d\\n", err);\n'
       '\t\tif (kai_bss_start || kai_bss_stop)\n'
       '\t\t\tpr_info("KAI_RSDB v5 iface validation if=%d bss=%d from=%d to=%d err=%d\\n",\n'
       '\t\t\t\tifp->ifidx, ifp->bsscfgidx, vif->wdev.iftype, type, err);')
# change_iface occurs earlier than start_ap; move module declarations to top
# so the diagnostic references are in scope.
a = s.index("static uint kai_bss_start;")
b = s.index("\nstatic bool kai_v5_eligible", a)
params = s[a:b]
s = s[:a] + s[b:]
v4_once('#include <linux/module.h>', '#include <linux/module.h>\n' + params + '\n')
p.write_text(s)
print("Instrumented v5 AP lifecycle modes and additional checkpoints in", p)


# V6: opt-in read-only probe of the vendor candidate two-word RSDB ABI.
# Report transport response length separately; data_get alone copies the
# requested number of bytes even if firmware returned a shorter response.
p = p.parent / "common.c"
s = p.read_text()
helper = r"""
/* V6: only read the candidate two-word ABI, never set rsdb_mode. */
static bool kai_rsdb_probe;
module_param(kai_rsdb_probe, bool, 0444);
MODULE_PARM_DESC(kai_rsdb_probe, "Read candidate 8-byte RSDB mode on exact Apple BCM4364");

void kai_rsdb_probe_state(struct brcmf_if *ifp, const char *stage)
{
	struct device *dev = ifp->drvr->bus_if->dev;
	struct pci_dev *pdev;
	__le32 words[2] = { 0, 0 };
	int ret;

	if (!kai_rsdb_probe || ifp->ifidx != 0 || !dev || !dev_is_pci(dev))
		return;
	pdev = to_pci_dev(dev);
	if (pdev->vendor != 0x14e4 || pdev->device != 0x4464 ||
	    pdev->subsystem_vendor != 0x106b || pdev->subsystem_device != 0x07bf)
		return;

	ret = brcmf_fil_iovar_data_get(ifp, "rsdb_mode", words, sizeof(words));
	pr_info("KAI_RSDB v6 probe stage=%s if=%d ret=%d requested=8 word0=0x%08x word1=0x%08x (check transport reply_len)\n",
		stage, ifp->ifidx, ret, ret ? 0 : le32_to_cpu(words[0]),
		ret ? 0 : le32_to_cpu(words[1]));
}

"""
v4_once('int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)', helper + 'int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)')
v4_once('\tkai_apsta_init(ifp);', '\tkai_rsdb_probe_state(ifp, "preinit-before-apsta");\n\tkai_apsta_init(ifp);\n\tkai_rsdb_probe_state(ifp, "preinit-after-apsta");')
p.write_text(s)

p = p.parent / "common.h"
s = p.read_text()
v4_once('int brcmf_c_preinit_dcmds(struct brcmf_if *ifp);',
        'void kai_rsdb_probe_state(struct brcmf_if *ifp, const char *stage);\nint brcmf_c_preinit_dcmds(struct brcmf_if *ifp);')
p.write_text(s)

p = p.parent / "cfg80211.c"
s = p.read_text()
within("kai_rsdb_snapshot", '\tfor (i = 0; i < ARRAY_SIZE(names); i++) {',
       '\tkai_rsdb_probe_state(sta, stage);\n\n\tfor (i = 0; i < ARRAY_SIZE(names); i++) {')
p.write_text(s)

# PCIe MSGBUF has the actual response length, unlike the FIL public API.
# Name check is before the query overwrites the request; log only exact
# rsdb_mode GET_VAR requests, not arbitrary buffers or security payloads.
p = p.parent / "msgbuf.c"
s = p.read_text()
if '#include "fwil.h"' not in s:
    v4_once('#include "proto.h"', '#include "proto.h"\n#include "fwil.h"')
within("brcmf_msgbuf_query_dcmd",
       '\tint err;\n',
       '\tint err;\n\tbool kai_rsdb_query = cmd == BRCMF_C_GET_VAR && buf &&\n'
       '\t\tlen >= sizeof("rsdb_mode") &&\n'
       '\t\t!memcmp(buf, "rsdb_mode", sizeof("rsdb_mode"));\n')
within("brcmf_msgbuf_query_dcmd",
       '\t*fwerr = msgbuf->ioctl_resp_status;',
       '\t*fwerr = msgbuf->ioctl_resp_status;\n'
       '\tif (kai_rsdb_query)\n'
       '\t\tpr_info("KAI_RSDB v6 transport if=%d request_len=%u reply_len=%u fwerr=%d\\n",\n'
       '\t\t\tifidx, len, (unsigned int)msgbuf->ioctl_resp_ret_len, *fwerr);')
p.write_text(s)
print("Instrumented v6 opt-in RSDB read and exact PCIe response length in", p)


# V7: single opt-in preinit write, based on vendor wl_config_t.
# Do not change radio up/down state or retry a rejected request.
p = p.parent / "common.c"
s = p.read_text()
helper = r"""
static int kai_rsdb_mode = -2;
module_param(kai_rsdb_mode, int, 0444);
MODULE_PARM_DESC(kai_rsdb_mode, "Experimental BCM4364 RSDB config (-2 untouched, -1 auto, 0 off, 1 on)");

static void kai_rsdb_mode_init(struct brcmf_if *ifp)
{
	struct device *dev = ifp->drvr->bus_if->dev;
	struct pci_dev *pdev;
	__le32 before[2] = { 0, 0 }, after[2] = { 0, 0 };
	__le32 req[2] = { 0, 0 };
	int ret, set_ret;

	if (kai_rsdb_mode == -2)
		return;
	if (kai_rsdb_mode < -1 || kai_rsdb_mode > 1) {
		pr_warn("KAI_RSDB v7 invalid requested mode=%d; no write\n",
			kai_rsdb_mode);
		return;
	}
	if (!kai_rsdb_probe || !kai_apsta || ifp->ifidx != 0 ||
	    !dev || !dev_is_pci(dev))
		return;
	pdev = to_pci_dev(dev);
	if (pdev->vendor != 0x14e4 || pdev->device != 0x4464 ||
	    pdev->subsystem_vendor != 0x106b || pdev->subsystem_device != 0x07bf)
		return;

	/* Require the observed V6 baseline and confirmed APSTA before writing. */
	{
		u32 apsta = 0;

		ret = brcmf_fil_iovar_int_get(ifp, "apsta", &apsta);
		if (ret || apsta != 1) {
			pr_warn("KAI_RSDB v7 skip: APSTA ret=%d raw=0x%x\n", ret, apsta);
			return;
		}
	}
	ret = brcmf_fil_iovar_data_get(ifp, "rsdb_mode", before, sizeof(before));
	pr_info("KAI_RSDB v7 before requested=%d ret=%d word0=0x%08x word1=0x%08x\n",
		kai_rsdb_mode, ret, le32_to_cpu(before[0]), le32_to_cpu(before[1]));
	if (ret || le32_to_cpu(before[0]) != 0 || le32_to_cpu(before[1]) != 1) {
		pr_warn("KAI_RSDB v7 skip: prewrite baseline differs from V6\n");
		return;
	}

	/* Vendor SET passes config and a zero-initialized status word.
	 * Apple ABI remains experimental; never copy returned status into SET.
	 */
	req[0] = cpu_to_le32((u32)kai_rsdb_mode);
	set_ret = brcmf_fil_iovar_data_set(ifp, "rsdb_mode", req, sizeof(req));
	ret = brcmf_fil_iovar_data_get(ifp, "rsdb_mode", after, sizeof(after));
	pr_info("KAI_RSDB v7 requested=%d set_ret=%d read_ret=%d word0=0x%08x word1=0x%08x\n",
		kai_rsdb_mode, set_ret, ret, le32_to_cpu(after[0]), le32_to_cpu(after[1]));
	if (set_ret || ret)
		pr_warn("KAI_RSDB v7 request not confirmed; no retry, continuing normal initialization\n");
	else if (le32_to_cpu(after[0]) != (u32)kai_rsdb_mode)
		pr_warn("KAI_RSDB v7 readback differs from request; no retry\n");
}

"""
v4_once('int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)', helper + 'int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)')
v4_once('\tkai_rsdb_probe_state(ifp, "preinit-after-apsta");',
        '\tkai_rsdb_probe_state(ifp, "preinit-after-apsta");\n\tkai_rsdb_mode_init(ifp);\n\tif (kai_rsdb_mode != -2)\n\t\tkai_rsdb_probe_state(ifp, "preinit-after-mode");')
p.write_text(s)
print("Instrumented V7 opt-in RSDB mode request in", p)
