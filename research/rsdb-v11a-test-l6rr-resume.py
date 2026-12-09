#!/usr/bin/env python3
"""V11a L6: three repeated primary AP -> STA -> explicit MCC -> STA cycles."""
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

def primary(cycle):
    global PROFILE, START
    START=int(time.time())
    phase=f"L6-C{cycle}"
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
    history=run("journalctl","-k","-b","--no-pager")
    if "KAI_RSDB v4 apsta set_ret=0 read_ret=0 raw=0x1" not in history:
        raise RuntimeError("missing fresh initialization readback")
    if "KAI_RSDB v11a after normal UP ret=0 value=1" not in history:
        raise RuntimeError("requires prior successful restoration in current boot")
    if re.search(r"Firmware has halted or crashed|Ucode asserted|TRAP [0-9]+\(|axi timeout|fatal reinit|PM: suspend entry|PM: suspend exit",history,re.I):
        raise RuntimeError("current boot contains fault or suspend evidence")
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
        if (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text()!=index:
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

FAULT_RESET=r"Firmware has halted or crashed|Ucode asserted|TRAP [0-9]+\(|axi timeout|bus is down\. we have nothing|fatal reinit|brcmf.*(query.*timeout|bus.*down|firmware.*crash)|brcmf_c_preinit_dcmds: Firmware:|KAI_RSDB v4 apsta before|KAI_RSDB v9 inband|PM: suspend entry|PM: suspend exit"
MARK="KAI_RSDB v11a after normal UP ret=0 value=1"
STA_SPEC="channel 40 (5200 MHz), width: 40 MHz, center1: 5190 MHz"

def main():
    global START
    if os.geteuid()!=0 or len(sys.argv)!=1:
        raise RuntimeError("run with sudo and no arguments")
    mcc=pathlib.Path(__file__).resolve().with_name("mcc.py")
    if not mcc.is_file():
        raise RuntimeError("missing pinned L5B companion mcc.py")
    for key,value in EXPECTED.items():
        if (DEV/key).read_text().strip()!=value:
            raise RuntimeError("device mismatch: "+key)
    if run("uname","-r").strip()!="7.3.6-300.fc45.x86_64" or "firmware-version: 01-68d7ff80" not in run("ethtool","-i",IFACE):
        raise RuntimeError("kernel/firmware mismatch")
    for k,v in {"kai_apsta":"Y","kai_ap_wlc_index":"1","kai_bss_stop":"Y",
                "kai_bss_start":"0","kai_rsdb_mode":"-2","kai_rsdb_down":"N",
                "kai_rsdb_probe":"N","kai_disable_inband_ds":"N","kai_apsta_restore":"Y"}.items():
        if pathlib.Path("/sys/module/brcmfmac/parameters",k).read_text().strip()!=v:
            raise RuntimeError("parameter mismatch: "+k)
    history=run("journalctl","-k","-b","--no-pager","-o","short-monotonic")
    pos=history.rfind(MARK)
    if pos<0:
        raise RuntimeError("missing prior primary restoration")
    suffix=history[pos+len(MARK):]
    if re.search(FAULT_RESET,suffix,re.I):
        raise RuntimeError("prior lifecycle continuity lost")
    # Resume only the known pre-creation interruption of cycle 2.
    previous=history.rfind(MARK,0,pos)
    initial=history.rfind(MARK,0,previous) if previous>=0 else -1
    if initial<0:
        raise RuntimeError("missing prior L5A and L6 cycle 1 restorations")
    earlier=[history[initial+len(MARK):previous],history[previous+len(MARK):pos]]
    if any(re.search(FAULT_RESET,segment,re.I) for segment in earlier):
        raise RuntimeError("earlier lifecycle continuity lost")
    if not re.search(r"KAI_RSDB bsscfg set if=0 bss=0 name=join .*ret=0",suffix):
        raise RuntimeError("missing STA join after interrupted cycle restoration")
    if re.search(r"KAI_RSDB v10 create v3 request|name=interface_remove",suffix):
        raise RuntimeError("secondary creation/removal attempted since latest restore; not safe to resume")
    for pattern in (r"KAI_RSDB v10 create v3 result ret=0 explicit=1 requested_core=1",
                    r"KAI_RSDB v5 bss .*enable=0 ret=0",
                    r"KAI_RSDB bsscfg set .*name=interface_remove .*ret=0"):
        if any(len(re.findall(pattern,segment))!=1 for segment in earlier):
            raise RuntimeError("requires completed L5B and L6 cycle 1 MCC lifecycles")
    boot=pathlib.Path("/proc/sys/kernel/random/boot_id").read_text()
    phy=(pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name
    index=(pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text()
    active=run("nmcli","-t","-f","UUID,DEVICE","connection","show","--active")
    matches=[l.split(":")[0] for l in active.splitlines() if l.endswith(":"+IFACE)]
    if len(matches)!=1 or not re.fullmatch(r"[0-9a-fA-F-]{36}",matches[0]):
        raise RuntimeError("cannot determine original active STA profile UUID")
    uuid=matches[0]
    if run("nmcli","-g","802-11-wireless.mode","connection","show","uuid",uuid).strip() not in ("","infrastructure"):
        raise RuntimeError("original connection is not infrastructure STA")
    if run("nmcli","-g","802-11-wireless.ssid","connection","show","uuid",uuid).strip()!="HONOR Magic6 Pro":
        raise RuntimeError("requires original authorized Honor hotspot")
    match=re.search(r"^Connected to ([0-9a-f:]+)",run("iw","dev",IFACE,"link"),re.I|re.M)
    if not match:
        raise RuntimeError("not associated")
    bssid=match[1]
    def wired_defaults():
        return tuple(tuple(sorted(re.sub(r"\s+expires\s+\d+sec\b","",l).strip()
                           for l in run("ip",family,"route","show","default").splitlines()
                           if not re.search(r"\bdev "+re.escape(IFACE)+r"\b",l)))
                     for family in ("-4","-6"))
    wired=wired_defaults()
    if not wired[0] or any("dev ap0 " in l for group in wired for l in group):
        raise RuntimeError("independent wired upstream required")
    START=int(time.time())
    def continuity():
        if pathlib.Path("/proc/sys/kernel/random/boot_id").read_text()!=boot:
            raise RuntimeError("boot changed")
        recent=run("journalctl","-k","-b","--since",f"@{START}","--no-pager")
        if re.search(FAULT_RESET,recent,re.I):
            raise RuntimeError("firmware fault/reset; stop without retries")
        if (pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name!=phy or (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text()!=index:
            raise RuntimeError("primary interface replaced")
        if wired_defaults()!=wired:
            raise RuntimeError("wired routes changed")
        if [l.split()[1] for l in run("iw","dev").splitlines() if l.strip().startswith("Interface ")]!=[IFACE]:
            raise RuntimeError("unexpected residual wireless interface")
    def sta():
        continuity()
        if STA_SPEC not in run("iw","dev",IFACE,"info") or not re.search(r"^Connected to "+re.escape(bssid)+r"\b",run("iw","dev",IFACE,"link"),re.I|re.M):
            raise RuntimeError("STA BSSID/chandef changed")
        if f"{uuid}:{IFACE}" not in run("nmcli","-t","-f","UUID,DEVICE","connection","show","--active").splitlines():
            raise RuntimeError("original STA profile not active")
        if struct.unpack("<I",query("apsta",4))[0]!=1:
            raise RuntimeError("APSTA not retained")
    sta()
    overall_start=START
    print("=== L6RR RESUME CYCLE 2/3: primary restoration and STA join already verified ===",flush=True)
    subprocess.run([sys.executable,"-u",str(mcc)],check=True)
    sta()
    print("L6RR CYCLE 2/3 PASS (resumed after pre-creation route metric guard)",flush=True)
    time.sleep(2)
    for cycle in range(3,4):
        print(f"=== L6RR CYCLE {cycle}/3 ===",flush=True)
        sta()
        cmd("nmcli","--wait","20","device","disconnect",IFACE)
        continuity()
        primary(cycle)
        # primary() has a separate journal window; retain the overall continuity check.
        START=overall_start
        continuity()
        cmd("nmcli","--wait","30","connection","up","uuid",uuid,"ifname",IFACE,timeout=40)
        sta()
        subprocess.run([sys.executable,"-u",str(mcc)],check=True)
        sta()
        print(f"L6RR CYCLE {cycle}/3 PASS",flush=True)
        time.sleep(2)
    print("L6RR PASS: cycles 2 and 3 completed; 3/3 across L6/L6R/L6RR in same boot, cycles 1 and 2 resumed before MCC creation.",flush=True)

def terminate(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")

if __name__=="__main__":
    signal.signal(signal.SIGTERM,terminate)
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print("STOP:",exc,file=sys.stderr,flush=True)
        sys.exit(1)
