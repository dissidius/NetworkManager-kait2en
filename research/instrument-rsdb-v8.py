#!/usr/bin/env python3
"""Apply V7, then an isolated V8 preinit experiment. Fail on anchor drift."""
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).with_name("instrument-rsdb.py")), str(root)], check=True)

def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"V8 expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

p = root / "common.c"
s = p.read_text()
s = once(s, "static int kai_rsdb_mode = -2;", r'''
/* V8: vendor-style DOWN before explicit mode SET, pre-registration only. */
static bool kai_rsdb_down;
module_param(kai_rsdb_down, bool, 0444);
MODULE_PARM_DESC(kai_rsdb_down, "Experimental BCM4364 preinit DOWN before forced RSDB SET; default off");
static int kai_rsdb_mode = -2;'''.lstrip())
s = once(s, "req[0] = cpu_to_le32((u32)kai_rsdb_mode);", r'''
if (kai_rsdb_down) {
		int down_ret;
		__le32 down_words[2] = { 0, 0 };
		u32 apsta = 0;

		/* Never perform DOWN on a registered/live netdev. Only the
		 * exact observed Apple device and firmware, mode 1 and no
		 * secondary interfaces. The V7 guards already ran above.
		 */
		if (kai_rsdb_mode != 1 || !ifp->ndev ||
		    ifp->ndev->reg_state != NETREG_UNINITIALIZED ||
		    ifp->drvr->config || ifp->drvr->iflist[1] ||
		    strcmp(ifp->drvr->fwver, "01-68d7ff80")) {
			pr_warn("KAI_RSDB v8 guard refused DOWN/SET; continuing preinit\n");
			return;
		}

		down_ret = brcmf_fil_cmd_data_set(ifp, BRCMF_C_DOWN, NULL, 0);
		pr_info("KAI_RSDB v8 preinit DOWN ret=%d\n", down_ret);
		if (down_ret)
			return;

		ret = brcmf_fil_iovar_int_get(ifp, "apsta", &apsta);
		pr_info("KAI_RSDB v8 after DOWN APSTA ret=%d raw=0x%x\n", ret, apsta);
		if (ret || apsta != 1)
			return;
		ret = brcmf_fil_iovar_data_get(ifp, "rsdb_mode", down_words,
					      sizeof(down_words));
		pr_info("KAI_RSDB v8 after DOWN mode ret=%d word0=0x%08x word1=0x%08x\n",
			ret, le32_to_cpu(down_words[0]), le32_to_cpu(down_words[1]));
		if (ret || le32_to_cpu(down_words[0]) != 0 ||
		    le32_to_cpu(down_words[1]) != 1)
			return;
		/* Do not issue an extra UP. The normal cfg80211 RF UP
		 * follows after registration; observe its readback there.
		 */
	}
	req[0] = cpu_to_le32((u32)kai_rsdb_mode);'''.lstrip())
# Expose a diagnostic helper; no extra writes or retries.
s = once(s, "int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)", r'''
void kai_rsdb_v8_after_up(struct brcmf_if *ifp, int up_ret)
{
	if (!kai_rsdb_down || ifp->ifidx != 0)
		return;
	pr_info("KAI_RSDB v8 normal UP ret=%d\n", up_ret);
	kai_rsdb_probe_state(ifp, "v8-after-normal-up");
}

int brcmf_c_preinit_dcmds(struct brcmf_if *ifp)'''.lstrip())
p.write_text(s)

p = root / "common.h"
s = p.read_text()
s = once(s, "void kai_rsdb_probe_state(struct brcmf_if *ifp, const char *stage);",
         "void kai_rsdb_probe_state(struct brcmf_if *ifp, const char *stage);\nvoid kai_rsdb_v8_after_up(struct brcmf_if *ifp, int up_ret);")
p.write_text(s)

p = root / "cfg80211.c"
s = p.read_text()
s = once(s, "\t/* make sure RF is ready for work */\n\tbrcmf_fil_cmd_int_set(ifp, BRCMF_C_UP, 0);",
         "\t/* make sure RF is ready for work */\n\terr = brcmf_fil_cmd_int_set(ifp, BRCMF_C_UP, 0);\n\tkai_rsdb_v8_after_up(ifp, err);\n\t/* Preserve existing handling of the UP result. */\n\terr = 0;")
p.write_text(s)
print("Instrumented V8 guarded preinit DOWN and normal UP readback")
