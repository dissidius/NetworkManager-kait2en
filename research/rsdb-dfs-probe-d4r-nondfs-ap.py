#!/usr/bin/env python3
"""Compare DFS GET support in an isolated non-DFS primary AP; no raw firmware SET."""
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
    assert (name, size) in (("apsta", 4), ("chanspec", 4), ("dfs_status", 12), ("dfs_status_all", 68), ("bcmerror", 4))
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

PROFILE = "Hotspot-V10-DFS-D4R"
START = int(time.time())
SPEC = "channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz"

def cmd(*args, timeout=30):
    subprocess.run(args, check=True, timeout=timeout)

def healthy():
    log = run("journalctl","-k","-b","--since",f"@{START}","--no-pager")
    if re.search(r"Firmware has halted or crashed|Ucode asserted|TRAP [0-9]+\(|axi timeout|bus is down\. we have nothing",log,re.I):
        raise RuntimeError("firmware fault detected")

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
                "kai_rsdb_probe":"N","kai_disable_inband_ds":"N"}.items():
        if pathlib.Path("/sys/module/brcmfmac/parameters",k).read_text().strip()!=v:
            raise RuntimeError("parameter mismatch: "+k)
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
    if "DFS_OFFLOAD" not in info:
        raise RuntimeError("DFS offload not advertised")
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
    if before not in (0,1):
        raise RuntimeError("unexpected APSTA value")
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
            "con-name",PROFILE,"ssid","RengokuZ-V10-DFS-D4R",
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
        for name,size in (("dfs_status",12),("dfs_status_all",68)):
            verify_ap()
            try:
                data=query(name,size)
            except FirmwareRejected:
                # Exact firmware rejection only; do not retry.
                healthy()
                try:
                    code,=struct.unpack("<i",query("bcmerror",4))
                    print(f"{name}: rejected; candidate last BCME={code} (non-atomic)",flush=True)
                except FirmwareRejected:
                    print(f"{name}: rejected; last error unavailable",flush=True)
                healthy()
                continue
            print(f"{name}: GET accepted, candidate response={data.hex(' ')}",flush=True)
            if name=="dfs_status":
                state,duration,ch,pad=struct.unpack("<IIHH",data)
                print(f"candidate state={state} duration_ms={duration} cleared=0x{ch:04x} pad={pad}",flush=True)
                if state not in STATES:
                    raise RuntimeError("unexpected DFS state ABI")
            else:
                version,count=struct.unpack_from("<HH",data)
                print(f"candidate version={version} count={count}",flush=True)
                if version!=1 or count>4:
                    raise RuntimeError("unexpected status-all ABI")
                for i in range(count):
                    record=struct.unpack_from("<IIHHHH",data,4+16*i)
                    print("candidate record",i,record,flush=True)
                    if record[0] not in STATES:
                        raise RuntimeError("unexpected per-core state ABI")
        verify_ap()
        print("AP-mode query comparison completed (rejections are valid observations).",flush=True)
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
            if after not in (0,1):
                raise RuntimeError("unexpected post-AP APSTA value")
            healthy()

def terminate(signum, frame):
    raise KeyboardInterrupt(f"signal {signum}")

if __name__=="__main__":
    signal.signal(signal.SIGTERM,terminate)
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        print("STOP:",exc,file=sys.stderr,flush=True)
        sys.exit(1)
