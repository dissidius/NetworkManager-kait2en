#!/usr/bin/env python3
"""V11a L3: verify restored APSTA survives ordinary station association; GET only."""
import os
import pathlib
import struct
import subprocess
import sys
import re
import time
import secrets
import signal

class FirmwareRejected(RuntimeError):
    pass

IFACE = "wlp5s0"
DEV = pathlib.Path("/sys/class/net") / IFACE / "device"
EXPECTED = {"vendor": "0x14e4", "device": "0x4464",
            "subsystem_vendor": "0x106b", "subsystem_device": "0x07bf",
            "revision": "0x04"}
STATES = {0:"IDLE", 1:"PREISM_CAC", 2:"ISM", 3:"CSA",
          4:"POSTISM_CAC", 5:"PREISM_OOC", 6:"POSTISM_OOC"}

def run(*args):
    return subprocess.check_output(args, text=True, timeout=10)

def query(name, size):
    # Linux brcmfmac vendor.h: five native 32-bit fields.
    # GET_VAR=262, set=0, offset=20; command buffer contains NUL-terminated iovar.
    assert (name, size) in (("apsta", 4), ("chanspec", 4))
    # Match brcmf_create_iovar(): name + NUL + zeroed response area.
    payload = name.encode("ascii") + b"\0" + bytes(size)
    wire_size = len(payload)
    request = struct.pack("=IiIII", 262, wire_size, 20, 0, 0) + payload
    print(f"=== GET {name} response_bytes={size} wire_bytes={wire_size} ===", flush=True)
    print("request:", request.hex(" "), flush=True)
    proc = subprocess.run(["iw", "dev", IFACE, "vendor", "recvbin",
                           "0x001018", "0x1", "-"], input=request,
                          capture_output=True, timeout=12)
    print("returncode:", proc.returncode, flush=True)
    if proc.stderr:
        print(proc.stderr.decode(errors="replace"), flush=True)
    print("raw vendor reply:", proc.stdout.hex(" "), flush=True)
    if proc.returncode:
        if proc.returncode == 204 and b"(-52)" in proc.stderr and not proc.stdout:
            raise FirmwareRejected("GET rejected with EBADE (-52)")
        raise RuntimeError("GET failed; stop without retry")
    # brcmfmac nests DATA=2 and LEN=1 inside the vendor reply.
    # Validate framing rather than interpreting arbitrary stdout as status.
    buf = proc.stdout
    attrs = {}
    while buf:
        if len(buf) < 4:
            raise ValueError("truncated attribute header")
        length, typ = struct.unpack_from("=HH", buf)
        aligned = (length + 3) & ~3
        if length < 4 or aligned > len(buf) or typ not in (1, 2) or typ in attrs:
            raise ValueError("unexpected attribute framing")
        attrs[typ] = buf[4:length]
        buf = buf[aligned:]
    if set(attrs) != {1,2} or len(attrs[1]) != 2:
        raise ValueError("missing vendor reply attributes")
    n, = struct.unpack("=H", attrs[1])
    if n != wire_size or len(attrs[2]) != wire_size:
        raise ValueError("unexpected reply length")
    print("data:", attrs[2].hex(" "), flush=True)
    return attrs[2][:size]

def main():
    if os.geteuid() != 0:
        raise RuntimeError("run with sudo")
    for key,value in EXPECTED.items():
        if (DEV/key).read_text().strip() != value:
            raise RuntimeError("device mismatch: "+key)
    if "firmware-version: 01-68d7ff80" not in run("ethtool","-i",IFACE):
        raise RuntimeError("firmware mismatch")
    if run("uname","-r").strip() != "7.3.6-300.fc45.x86_64":
        raise RuntimeError("kernel mismatch")
    for k,v in {"kai_apsta":"Y","kai_ap_wlc_index":"-1","kai_bss_stop":"Y",
                "kai_bss_start":"0","kai_rsdb_mode":"-2","kai_rsdb_down":"N",
                "kai_rsdb_probe":"N","kai_disable_inband_ds":"N",
                "kai_apsta_restore":"Y"}.items():
        if pathlib.Path("/sys/module/brcmfmac/parameters",k).read_text().strip()!=v:
            raise RuntimeError("parameter mismatch: "+k)
    phy = (pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name
    index = (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text().strip()
    # Require same boot and a recorded successful L2B restoration before
    # attributing APSTA1 to teardown rather than firmware initialization.
    history=run("journalctl","-k","-b","--no-pager","-o","short-monotonic")
    marker="KAI_RSDB v11a after normal UP ret=0 value=1"
    last=history.rfind(marker)
    if last < 0:
        raise RuntimeError("no successful restoration in current boot; L2B continuity not established")
    suffix=history[last+len(marker):]
    if re.search(r"brcmf_c_preinit_dcmds: Firmware:|KAI_RSDB v4 apsta before|KAI_RSDB v9 inband|Ucode asserted|Firmware has halted or crashed|TRAP [0-9]+\(|PM: suspend entry|PM: suspend exit|fatal reinit|axi timeout",suffix,re.I):
        raise RuntimeError("firmware or suspend transition after L2B; continuity lost")
    if not re.search(r"KAI_RSDB bsscfg set if=0 bss=0 name=join .*ret=0",suffix):
        raise RuntimeError("no normal station join after restoration")
    print("Current boot contains restoration marker and subsequent successful join; no observed reinitialization.",flush=True)
    interfaces=run("iw","dev")
    if [l.split()[1] for l in interfaces.splitlines() if l.strip().startswith("Interface ")] != [IFACE]:
        raise RuntimeError("unexpected wireless interfaces")
    info=run("iw","dev",IFACE,"info")
    if not re.search(r"^\s*type managed$",info,re.M):
        raise RuntimeError("expected managed interface")
    link=run("iw","dev",IFACE,"link")
    match=re.search(r"^Connected to ([0-9a-f:]+)",link,re.M|re.I)
    if not match:
        raise RuntimeError("connect to an authorized Wi-Fi network normally first")
    print("PHY:",phy,"ifindex:",index,flush=True)
    print(link,flush=True)
    print(run("nmcli","device","status"),flush=True)
    print(run("ip","-4","route"),flush=True)
    apsta,=struct.unpack("<I",query("apsta",4))
    if apsta not in (0,1):
        raise RuntimeError("unexpected APSTA value")
    chanspec,=struct.unpack("<I",query("chanspec",4))
    print(f"APSTA after STA association: {apsta}",flush=True)
    print(f"STA chanspec: 0x{chanspec:x}",flush=True)
    final=run("iw","dev",IFACE,"link")
    if not re.search(r"^Connected to "+re.escape(match[1])+r"\b",final,re.M|re.I):
        raise RuntimeError("association changed")
    if (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text().strip()!=index:
        raise RuntimeError("interface replaced")
    if (pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name!=phy:
        raise RuntimeError("PHY replaced")
    if apsta != 1:
        raise RuntimeError("APSTA not retained after station association")
    history=run("journalctl","-k","-b","--no-pager","-o","short-monotonic")
    if re.search(r"brcmf_c_preinit_dcmds: Firmware:|KAI_RSDB v4 apsta before|KAI_RSDB v9 inband|Ucode asserted|Firmware has halted or crashed|TRAP [0-9]+\(|PM: suspend entry|PM: suspend exit|fatal reinit|axi timeout",history[history.rfind(marker)+len(marker):],re.I):
        raise RuntimeError("firmware continuity lost during query")
    print("L3 PASS: APSTA retained at 1 after normal STA association; no configuration changes.",flush=True)

if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print("STOP:",exc,file=sys.stderr,flush=True)
        sys.exit(1)
