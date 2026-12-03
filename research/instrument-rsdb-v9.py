#!/usr/bin/env python3
"""Apply V8 then isolate the negotiated PCIe in-band deep-sleep feature."""
from pathlib import Path
import subprocess
import sys

root = Path(sys.argv[1])
subprocess.run([sys.executable, str(Path(__file__).with_name("instrument-rsdb-v8.py")), str(root)], check=True)

def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f"V9 expected one anchor, got {s.count(old)}: {old!r}")
    return s.replace(old, new, 1)

p = root / "pcie.c"
s = p.read_text()
s = once(s, '#include "common.h"', r'''
#include "common.h"

/* Read-only at runtime: select before firmware shared-RAM negotiation. */
static bool kai_disable_inband_ds;
module_param(kai_disable_inband_ds, bool, 0444);
MODULE_PARM_DESC(kai_disable_inband_ds,
		 "Experimental Apple BCM4364: omit in-band deep-sleep host capability (default off)");

static bool kai_v9_exact_device(struct pci_dev *pdev)
{
	return pdev->vendor == 0x14e4 && pdev->device == 0x4464 &&
	       pdev->subsystem_vendor == 0x106b &&
	       pdev->subsystem_device == 0x07bf && pdev->revision == 0x04;
}'''.lstrip())
# Leave the existing no-OOB capability and all other bits unchanged. When
# omitted, the zero-initialized state remains NONE as in the legacy path.
s = once(s, r'''		if ((shared->flags & BRCMF_PCIE_SHARED_INBAND_DS) &&
		    shared->mb_via_ctl &&
		    (devinfo->ci->chip == BRCM_CC_4364_CHIP_ID ||
		     devinfo->ci->chip == BRCM_CC_4377_CHIP_ID)) {
			host_cap |= BRCMF_HOSTCAP_DS_INBAND_DW;
			devinfo->ds_state = BRCMF_PCIE_DS_ALLOWED;
		}''', r'''		if ((shared->flags & BRCMF_PCIE_SHARED_INBAND_DS) &&
		    shared->mb_via_ctl &&
		    (devinfo->ci->chip == BRCM_CC_4364_CHIP_ID ||
		     devinfo->ci->chip == BRCM_CC_4377_CHIP_ID) &&
		    !(kai_disable_inband_ds && kai_v9_exact_device(devinfo->pdev))) {
			host_cap |= BRCMF_HOSTCAP_DS_INBAND_DW;
			devinfo->ds_state = BRCMF_PCIE_DS_ALLOWED;
		}
		if (kai_v9_exact_device(devinfo->pdev))
			dev_info(&devinfo->pdev->dev,
				 "KAI_RSDB v9 inband requested_disable=%d fw_support=%d mailbox_ctl=%d host_advertised=%d host_cap=0x%x state=%d\n",
				 kai_disable_inband_ds,
				 !!(shared->flags & BRCMF_PCIE_SHARED_INBAND_DS),
				 !!shared->mb_via_ctl,
				 !!(host_cap & BRCMF_HOSTCAP_DS_INBAND_DW),
				 host_cap, devinfo->ds_state);''')
# Detect unexpected firmware requests even with host capability omitted.
# Keep the preexisting NONE-state ACK behavior; do not change the protocol
# or infer that omitting a host bit guarantees all firmware sleep is off.
s = once(s, r'''	if (devinfo->ds_state == BRCMF_PCIE_DS_NONE) {
		brcmf_pcie_send_mb_data(devinfo, BRCMF_H2D_HOST_DS_ACK);''', r'''	if (devinfo->ds_state == BRCMF_PCIE_DS_NONE) {
		if (kai_disable_inband_ds && kai_v9_exact_device(devinfo->pdev))
			dev_warn_ratelimited(&devinfo->pdev->dev,
					     "KAI_RSDB v9 unexpected DS_ENTER_REQ with host inband capability omitted; legacy ACK preserved\n");
		brcmf_pcie_send_mb_data(devinfo, BRCMF_H2D_HOST_DS_ACK);''')
p.write_text(s)
print("Instrumented V9 opt-in PCIe in-band capability isolation")
