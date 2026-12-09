#!/usr/bin/env python3
"""V11a L6W-A: primary AP restoration after fresh firmware initialization on resume."""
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

PROFILE = None
START = int(time.time())
SPEC = "channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz"

def cmd(*args, timeout=30):
    subprocess.run(args, check=True, timeout=timeout)

def healthy():
    log = run("journalctl","-k","-b","--since",f"@{START}","--no-pager")
    if re.search(r"Firmware has halted or crashed|Ucode asserted|TRAP [0-9]+\(|axi timeout|bus is down\. we have nothing|fatal reinit|brcmf.*(query.*timeout|bus.*down|firmware.*crash)|brcmf_c_preinit_dcmds: Firmware:|KAI_RSDB v4 apsta before|KAI_RSDB v9 inband|PM: suspend entry|PM: suspend exit",log,re.I):
        raise RuntimeError("firmware fault detected")

def main():
    global PROFILE
    if len(sys.argv) != 1:
        raise RuntimeError("L6W-A takes no arguments")
    phase="L6WA"
    expect=1
    PROFILE="Hotspot-V11a-"+phase
    print("Phase:",phase,"expected post-AP APSTA:",expect,flush=True)
    if os.geteuid() != 0:
        raise RuntimeError("run with sudo")
    for key,value in EXPECTED.items():
        if (DEV/key).read_text().strip() != value:
            raise RuntimeError("device mismatch: "+key)
    if "firmware-version: 01-68d7ff80" not in run("ethtool","-i",IFACE):
        raise RuntimeError("firmware mismatch")
    if run("uname","-r").strip() != "7.3.6-300.fc45.x86_64":
        raise RuntimeError("kernel mismatch")
    for k,v in {"kai_apsta":"Y","kai_ap_wlc_index":"1","kai_bss_stop":"Y",
                "kai_bss_start":"0","kai_rsdb_mode":"-2","kai_rsdb_down":"N",
                "kai_rsdb_probe":"N","kai_disable_inband_ds":"N",
                "kai_apsta_restore":"Y" if expect else "N"}.items():
        if pathlib.Path("/sys/module/brcmfmac/parameters",k).read_text().strip()!=v:
            raise RuntimeError("parameter mismatch: "+k)
    history=run("journalctl","-k","-b","--no-pager","-o","short-monotonic")
    init=list(re.finditer(r"^.*brcmf_c_preinit_dcmds: Firmware: BCM4364/0 .*FWID 01-68d7ff80\s*$",history,re.M))
    if not init:
        raise RuntimeError("missing exact firmware initialization marker")
    latest=init[-1]
    suffix=history[latest.end():]
    if "KAI_RSDB v4 apsta set_ret=0 read_ret=0 raw=0x1" not in suffix:
        raise RuntimeError("missing APSTA initialization readback in latest firmware session")
    if re.search(r"KAI_RSDB v11a primary stop|KAI_RSDB v10 create v3 request|name=interface_remove",suffix):
        raise RuntimeError("AP lifecycle already attempted since latest firmware initialization")
    if re.search(r"Firmware has halted or crashed|Ucode asserted|TRAP [0-9]+\(|axi timeout|fatal reinit|bus is down\. we have nothing|brcmf.*(query.*timeout|bus.*down|firmware.*crash)|PM: suspend entry|KAI_RSDB v9 inband|brcmf_c_preinit_dcmds: Firmware:",suffix,re.I):
        raise RuntimeError("fault, suspend or later firmware initialization since latest marker")
    entry=history.rfind("PM: suspend entry")
    resume=history.rfind("PM: suspend exit")
    if entry>=0 and (resume<entry or entry>latest.start()):
        raise RuntimeError("suspend/resume sequence not completed before current firmware session")
    print("Latest firmware initialization:",latest.group().strip(),flush=True)
    print("Fresh firmware session verified; older boot restoration markers excluded.",flush=True)
    if run("iw","dev",IFACE,"link").strip() != "Not connected.":
        raise RuntimeError("Wi-Fi must already be disconnected")
    if not run("nmcli","-g","GENERAL.STATE","device","show",IFACE).startswith("30"):
        raise RuntimeError("NetworkManager Wi-Fi not disconnected")
    phy = (pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name
    index = (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text()
    if [l.split()[1] for l in run("iw","dev").splitlines() if l.strip().startswith("Interface ")] != [IFACE]:
        raise RuntimeError("unexpected wireless interfaces")
    reg = run("iw","reg","get")
    print(reg,flush=True)
    if not re.search(r"^country AL:",reg,re.M):
        raise RuntimeError("actual Albanian domain required")
    info=run("iw","phy",phy,"info")
    for ch in (36,40,44,48):
        lines=[l for l in info.splitlines() if re.search(r"\["+str(ch)+r"\]",l)]
        if len(lines)!=1 or re.search(r"disabled|no IR|radar detection|no 80\s*MHz",lines[0],re.I):
            raise RuntimeError("non-DFS AP chandef unavailable")
    routes = tuple(run("ip",family,"route","show","default") for family in ("-4","-6"))
    if not routes[0].strip() or any(IFACE in route for route in routes):
        raise RuntimeError("expected existing non-Wi-Fi upstream")
    if PROFILE in run("nmcli","-t","-f","NAME","connection","show").splitlines():
        raise RuntimeError("temporary profile already exists")
    before, = struct.unpack("<I",query("apsta",4))
    print(f"APSTA before primary AP: {before}",flush=True)
    if before != 1:
        raise RuntimeError("requires fresh APSTA=1 baseline; do not force firmware SET")
    healthy()
    def verify_ap():
        healthy()
        current = run("iw","dev",IFACE,"info")
        print(current,flush=True)
        if SPEC not in current or not re.search(r"^\s*type AP$",current,re.M):
            raise RuntimeError("unexpected AP chandef")
        if (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text()!=index or (pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name!=phy:
            raise RuntimeError("interface replaced")
        if tuple(run("ip",family,"route","show","default") for family in ("-4","-6"))!=routes:
            raise RuntimeError("upstream route changed")
        if run("iw","dev",IFACE,"station","dump").strip():
            raise RuntimeError("unexpected client; stop")
    created=False
    try:
        # Random WPA2 key never printed; no client, IP address, DHCP or NAT.
        cmd("nmcli","connection","add","type","wifi","ifname",IFACE,
            "con-name",PROFILE,"ssid","RengokuZ-V11a-"+phase,
            "connection.autoconnect","no","802-11-wireless.mode","ap",
            "802-11-wireless.band","a","802-11-wireless.channel","36",
            "802-11-wireless.channel-width","80","wifi-sec.key-mgmt","wpa-psk",
            "wifi-sec.psk",secrets.token_hex(24),"ipv4.method","disabled",
            "ipv6.method","disabled")
        created=True
        cmd("nmcli","--wait","20","connection","up",PROFILE,"ifname",IFACE)
        time.sleep(2)
        verify_ap()
        during, = struct.unpack("<I",query("apsta",4))
        print(f"APSTA during primary AP: {during} (expected 0)",flush=True)
        if during != 0:
            raise RuntimeError("unexpected primary APSTA value")
        chanspec, = struct.unpack("<I",query("chanspec",4))
        print(f"AP-mode positive control chanspec=0x{chanspec:x}",flush=True)
        if chanspec != 0xe02a:
            raise RuntimeError("AP-mode chanspec control mismatch")
        verify_ap()
        print("Primary AP active and validated; begin ordinary teardown.",flush=True)
    finally:
        if created:
            healthy() # no more wireless operations after detected firmware fault
            active=run("nmcli","-t","-f","NAME,DEVICE","connection","show","--active")
            if f"{PROFILE}:{IFACE}" in active.splitlines():
                cmd("nmcli","--wait","20","device","disconnect",IFACE)
            cmd("nmcli","connection","delete",PROFILE)
            if not run("nmcli","-g","GENERAL.STATE","device","show",IFACE).startswith("30"):
                raise RuntimeError("Wi-Fi not returned to disconnected state")
            if tuple(run("ip",family,"route","show","default") for family in ("-4","-6"))!=routes:
                raise RuntimeError("upstream route changed")
            healthy()
            print("Cleanup verified; Wi-Fi disconnected, upstream unchanged.",flush=True)
            if (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text()!=index:
                raise RuntimeError("interface replaced during cleanup")
            if run("iw","dev",IFACE,"link").strip()!="Not connected.":
                raise RuntimeError("unexpected association after cleanup")
            after, = struct.unpack("<I",query("apsta",4))
            print(f"APSTA after primary AP: {after}",flush=True)
            healthy()
    log=run("journalctl","-k","-b","--since",f"@{START}","--no-pager")
    markers=[l for l in log.splitlines() if "KAI_RSDB v11a" in l]
    print("=== V11a restoration markers ===",flush=True)
    for line in markers:
        print(line,flush=True)
    if sum("after normal UP ret=0 value=1" in l for l in markers)!=1:
        raise RuntimeError("expected exactly one new successful restoration")
    if after != expect:
        raise RuntimeError(f"post-AP APSTA mismatch: expected {expect}, got {after}")
    if expect:
        for marker in ("primary stop eligible=1","down APSTA SET ret=0",
                       "down APSTA after ret=0 value=1","restore confirmed_down=1",
                       "after normal UP ret=0 value=1"):
            if not any(marker in line for line in markers):
                raise RuntimeError("missing restoration evidence: "+marker)
    elif markers:
        raise RuntimeError("unexpected restoration log with feature disabled")
    print(f"{phase} PASS: APSTA {before} -> {during} -> {after}",flush=True)

def terminate(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")

if __name__=="__main__":
    signal.signal(signal.SIGTERM,terminate)
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print("STOP:",exc,file=sys.stderr,flush=True)
        sys.exit(1)
