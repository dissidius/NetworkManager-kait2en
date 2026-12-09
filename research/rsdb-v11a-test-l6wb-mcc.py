#!/usr/bin/env python3
"""V11a L6WB: isolated VHT80 MCC with temporary hostapd, no NM AP activation."""
import os
import pathlib
import struct
import subprocess
import sys
import re
import time
import secrets
import signal
import tempfile
import shutil
import shlex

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

AP="ap0"
PROFILE="Hotspot-V11a-L6WB-MCC"
START=int(time.time())
FAULT=r"Ucode asserted|Firmware has halted or crashed|TRAP [0-9]+\(|fatal reinit|axi timeout|bus is down\. we have nothing|brcmf.*(query.*timeout|bus.*down|firmware.*crash)"
RESET=r"brcmf_c_preinit_dcmds: Firmware:|KAI_RSDB v4 apsta before|KAI_RSDB v9 inband|PM: suspend entry|PM: suspend exit"
MARK="KAI_RSDB v11a after normal UP ret=0 value=1"

def cmd(*args,timeout=30):
    subprocess.run(args,check=True,timeout=timeout)

def log():
    return run("journalctl","-k","-b","--since",f"@{START}","--no-pager","-o","short-monotonic")

def healthy():
    if re.search(FAULT+"|"+RESET,log(),re.I):
        raise RuntimeError("firmware fault or reinitialization; no further wireless operations")

def scalar(name):
    return struct.unpack("<I",query(name,4))[0]

def main():
    if os.geteuid()!=0:
        raise RuntimeError("run with sudo")
    for k,v in EXPECTED.items():
        if (DEV/k).read_text().strip()!=v:
            raise RuntimeError("device mismatch: "+k)
    if run("uname","-r").strip()!="7.3.6-300.fc45.x86_64":
        raise RuntimeError("kernel mismatch")
    if "firmware-version: 01-68d7ff80" not in run("ethtool","-i",IFACE):
        raise RuntimeError("firmware mismatch")
    for k,v in {"kai_apsta":"Y","kai_apsta_restore":"Y","kai_ap_wlc_index":"1",
                "kai_bss_stop":"Y","kai_bss_start":"0","kai_rsdb_mode":"-2",
                "kai_rsdb_down":"N","kai_rsdb_probe":"N","kai_disable_inband_ds":"N"}.items():
        if pathlib.Path("/sys/module/brcmfmac/parameters",k).read_text().strip()!=v:
            raise RuntimeError("parameter mismatch: "+k)
    history=run("journalctl","-k","-b","--no-pager","-o","short-monotonic")
    pos=history.rfind(MARK)
    if pos<0:
        raise RuntimeError("missing same-boot primary restoration")
    suffix=history[pos+len(MARK):]
    # Require restoration in the current firmware session, not merely same boot.
    init=history.rfind("brcmf_c_preinit_dcmds: Firmware:")
    if init<0 or init>pos or "FWID 01-68d7ff80" not in history[init:history.index("\n",init)]:
        raise RuntimeError("latest exact firmware initialization not established")
    if "KAI_RSDB v4 apsta set_ret=0 read_ret=0 raw=0x1" not in history[init:pos]:
        raise RuntimeError("missing current-session initialization APSTA readback")
    if re.search(FAULT+"|"+RESET,history[init+len("brcmf_c_preinit_dcmds: Firmware:"):pos],re.I):
        # The expected APSTA initialization and resume-exit markers occur before restoration.
        segment=history[init:pos].splitlines()[1:]
        segment="\n".join(l for l in segment if "KAI_RSDB v4 apsta before" not in l and "PM: suspend exit" not in l)
        if re.search(FAULT+"|"+RESET,segment,re.I):
            raise RuntimeError("fault or later reset before restoration")
    if re.search(r"KAI_RSDB v10 create v3 request|name=interface_remove",suffix):
        raise RuntimeError("secondary lifecycle already attempted since latest restoration")
    print("Fresh post-resume primary restoration verified.",flush=True)
    if re.search(FAULT+"|"+RESET,suffix,re.I) or not re.search(r"KAI_RSDB bsscfg set if=0 bss=0 name=join .*ret=0",suffix):
        raise RuntimeError("primary restoration to STA continuity not established")
    phy=(pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name
    index=(pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text().strip()
    def interfaces():
        return sorted(l.split()[1] for l in run("iw","dev").splitlines() if l.strip().startswith("Interface "))
    if interfaces()!=[IFACE] or pathlib.Path("/sys/class/net",AP).exists():
        raise RuntimeError("unexpected interface; do not remove existing devices")
    if PROFILE in run("nmcli","-t","-f","NAME","connection","show").splitlines():
        raise RuntimeError("temporary profile exists")
    link=run("iw","dev",IFACE,"link")
    match=re.search(r"^Connected to ([0-9a-f:]+)",link,re.I|re.M)
    if not match:
        raise RuntimeError("requires associated STA")
    bssid=match[1]
    if not re.search(r"^\s*SSID: Rengoku\s*$",link,re.M):
        raise RuntimeError("requires authorized Rengoku upstream")
    sta_info=run("iw","dev",IFACE,"info")
    m=re.search(r"^\s*(channel (\d+) \((\d+) MHz\), width: (20|40|80) MHz, center1: (\d+) MHz)\s*$",sta_info,re.M)
    if not m:
        raise RuntimeError("unsupported or unknown STA chandef")
    SPEC=m[1]
    channel,freq,width,center=map(int,m.groups()[1:])
    # Only contiguous non-DFS low and upper 80 MHz blocks; never select DFS.
    blocks=((36,40,44,48),(149,153,157,161))
    freqs=tuple(center-width//2+10+20*i for i in range(width//20))
    if freq!=5000+5*channel or freq not in freqs:
        raise RuntimeError("inconsistent primary frequency")
    components=tuple((f-5000)//5 for f in freqs)
    if any(5000+5*c!=f for c,f in zip(components,freqs)):
        raise RuntimeError("inconsistent constituent frequencies")
    allowed=[]
    for block in blocks:
        for off in range(0,4,width//20):
            allowed.append(block[off:off+width//20])
    if components not in allowed or channel not in components:
        raise RuntimeError("STA outside allowed non-DFS MCC blocks")
    expected_spec=0xc000 | {20:0x1000,40:0x1800,80:0x2000}[width] | (components.index(channel)<<8) | ((center-5000)//5)
    print(f"Current STA chandef: {SPEC}; components={components}; expected firmware chanspec=0x{expected_spec:04x}",flush=True)
    if channel not in (149,153,157,161) or (width,center)!=(80,5775):
        raise RuntimeError("requires upper non-DFS STA 80 MHz block, center5775")
    AP_SPEC="channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz"
    ap_components=(36,40,44,48)
    ap_center=5210
    ap_width=80
    ap_expected=0xe02a
    if set(components)&set(ap_components) or abs(center-ap_center)<(width+ap_width)//2:
        raise RuntimeError("overlapping STA and AP chandefs")
    print(f"Planned MCC AP chandef: {AP_SPEC}; components={ap_components}; expected firmware chanspec=0x{ap_expected:04x}",flush=True)
    if not shutil.which("hostapd"):
        raise RuntimeError("hostapd unavailable")
    # Do not alter any running system hostapd service.
    if subprocess.run(["systemctl","is-active","--quiet","hostapd"],timeout=5).returncode==0:
        raise RuntimeError("existing hostapd service active")
    reg=run("iw","reg","get")
    print(reg,flush=True)
    if not re.search(r"^country AL:",reg,re.M):
        raise RuntimeError("actual Albanian regulatory domain required")
    info=run("iw","phy",phy,"info")
    for i,ch in enumerate(ap_components):
        lines=[l for l in info.splitlines() if re.search(r"\["+str(ch)+r"\]",l)]
        print("Channel",ch,lines,flush=True)
        if len(lines)!=1 or re.search(r"disabled|no IR|radar detection",lines[0],re.I):
            raise RuntimeError("constituent channel not available for AP")
        if ap_width==80 and re.search(r"no 80\s*MHz",lines[0],re.I):
            raise RuntimeError("80 MHz prohibited")
        if ap_width==40 and re.search(r"no HT40"+(r"\+" if i==0 else "-"),lines[0],re.I):
            raise RuntimeError("40 MHz prohibited")
        if ap_width==20 and re.search(r"no 20\s*MHz",lines[0],re.I):
            raise RuntimeError("20 MHz prohibited")
    if re.search(r"no HT40\+",next(l for l in info.splitlines() if re.search(r"\[36\]",l)),re.I):
        raise RuntimeError("HT40+ prohibited on AP primary channel")
    global_reg=reg.split("phy#",1)[0]
    permitted=False
    for line in global_reg.splitlines():
        rule=re.search(r"\((\d+) - (\d+) @ (\d+)\)",line)
        if rule:
            lo,hi,bw=map(int,rule.groups())
            if lo<=ap_center-ap_width//2 and hi>=ap_center+ap_width//2 and bw>=ap_width and not re.search(r"\bDFS\b|NO-IR",line):
                permitted=True
    if not permitted:
        raise RuntimeError("global regulatory rule does not permit requested block")
    # Do not modify txpower, regulatory domain, STA power or Ethernet.
    def defaults():
        # Only countdown metadata and display ordering are normalized.
        # Preserve family, gateway, interface, metric, protocol, flags and all other fields.
        return tuple(tuple(sorted(re.sub(r"\s+expires\s+\d+sec\b","",l).strip()
                                  for l in run("ip",family,"route","show","default").splitlines()))
                     for family in ("-4","-6"))
    routes=defaults()
    gw_routes=run("ip","-4","route","show","default","dev",IFACE)
    gws=re.findall(r"^default via ([0-9.]+)",gw_routes,re.M)
    if len(gws)!=1 or not any(l.startswith("default ") and f"dev {IFACE} " not in l for l in routes[0]):
        raise RuntimeError("expected Wi-Fi gateway and independent wired upstream")
    gw=gws[0]
    if gw!="192.168.137.1" or not re.search(r"\bsrc 192\.168\.137\.34\b",gw_routes):
        raise RuntimeError("gateway/source differs from scoped Windows ICMP rule; verify rule before testing")
    # Rengoku test: known normal metric 600 and temporary +20000 penalty.
    # Only allow this metric transition before the measured baseline.
    def sta_v4(snapshot):
        rows=[l for l in snapshot[0] if re.search(r"\bdev "+re.escape(IFACE)+r"\b",l)]
        if len(rows)!=1:
            raise RuntimeError("expected exactly one STA IPv4 default")
        m=re.search(r"\bmetric (600|20600)\b",rows[0])
        if not m:
            raise RuntimeError("unexpected STA metric: "+rows[0])
        return re.sub(r"\bmetric (600|20600)\b","metric 600",rows[0]),int(m[1])
    original_sta,initial_metric=sta_v4(routes)
    if initial_metric==600:
        print("Initial STA metric normal (600)",flush=True)
    else:
        print("Initial STA metric penalized (20600); waiting for normal metric",flush=True)
    def check_sta(require_routes=True):
        healthy()
        if (pathlib.Path("/sys/class/net")/IFACE/"ifindex").read_text().strip()!=index or (pathlib.Path("/sys/class/net")/IFACE/"phy80211").resolve().name!=phy:
            raise RuntimeError("STA identity changed")
        inf=run("iw","dev",IFACE,"info")
        if SPEC not in inf or not re.search(r"^\s*type managed$",inf,re.M):
            raise RuntimeError("STA chandef/type changed")
        if not re.search(r"^Connected to "+re.escape(bssid)+r"\b",run("iw","dev",IFACE,"link"),re.I|re.M):
            raise RuntimeError("STA association changed")
        current=defaults()
        if require_routes and current!=routes:
            print("Expected default routes (IPv4, IPv6):",routes,flush=True)
            print("Observed default routes (IPv4, IPv6):",current,flush=True)
            raise RuntimeError("default routes changed")
    def sample(label, count, minimum, verify):
        print(f"=== {label}: {count} probes, minimum {minimum} replies ===",flush=True)
        replies=misses=streak=0
        for i in range(count):
            tick=time.monotonic()
            verify()
            p=subprocess.run(["ping","-n","-I",IFACE,"-c","1","-W","1",gw],
                             text=True,capture_output=True,timeout=4)
            print(f"{label} probe {i+1}/{count} rc={p.returncode}",flush=True)
            print(p.stdout+p.stderr,flush=True)
            if p.returncode==0:
                replies+=1
                streak=0
            elif p.returncode==1:
                misses+=1
                streak+=1
            else:
                raise RuntimeError("ping execution error")
            if streak>=3:
                print(f"{label}: early abort after three consecutive misses",flush=True)
                break
            time.sleep(max(0,1-(time.monotonic()-tick)))
        passed=replies>=minimum and replies+misses==count
        print(f"{label} summary: sent={replies+misses} replies={replies} misses={misses} pass={int(passed)}",flush=True)
        return passed
    def check_ap():
        check_sta()
        inf=run("iw","dev",AP,"info")
        print(inf,flush=True)
        if AP_SPEC not in inf or not re.search(r"^\s*type AP$",inf,re.M):
            raise RuntimeError("AP chandef/type mismatch")
        if (pathlib.Path("/sys/class/net")/AP/"phy80211").resolve().name!=phy:
            raise RuntimeError("AP PHY mismatch")
        if run("iw","dev",AP,"station","dump").strip():
            raise RuntimeError("unexpected AP client")
        for family in ("-4","-6"):
            if run("ip",family,"-o","addr","show","dev",AP).strip():
                raise RuntimeError("unexpected AP IP address")
    # Bound post-association stabilization, with wired defaults immutable.
    def wired_only(snapshot):
        return tuple(tuple(l for l in group if not re.search(r"\bdev "+re.escape(IFACE)+r"\b",l)) for group in snapshot)
    wired=wired_only(routes)
    previous=None
    stable=0
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:
        check_sta(require_routes=False)
        current=defaults()
        if wired_only(current)!=wired:
            print("Expected wired routes:",wired,"Observed:",wired_only(current),flush=True)
            raise RuntimeError("wired defaults changed during settling")
        identity,metric=sta_v4(current)
        if identity!=original_sta:
            print("Expected STA route identity:",original_sta,"Observed:",identity,flush=True)
            raise RuntimeError("STA gateway/interface/source/protocol changed during settling")
        if current!=previous:
            print("Route settling snapshot (IPv4, IPv6):",current,flush=True)
            previous=current
            stable=1
        else:
            stable+=1
        if stable>=6 and metric==600:
            routes=current
            break
        time.sleep(1)
    else:
        raise RuntimeError("default routes failed to stabilize")
    if sta_v4(routes)!=(original_sta,600):
        raise RuntimeError("STA IPv4 route not at expected normal metric")
    print("Default routes stable for six samples:",routes,flush=True)
    check_sta()
    if scalar("apsta")!=1 or scalar("chanspec")!=expected_spec:
        raise RuntimeError("restored firmware baseline not retained after STA join")
    print("L6WB initial APSTA=1; same-boot primary restoration and subsequent STA join verified.",flush=True)
    if not sample("STA_BASELINE",20,19,check_sta):
        raise RuntimeError("unstable upstream baseline; no AP created")
    created=False
    proc=None
    active_pass=False
    with tempfile.TemporaryDirectory(prefix="rsdb-l6wb-",dir="/run") as tmp:
        config=pathlib.Path(tmp)/"hostapd.conf"
        hostlog=pathlib.Path(tmp)/"hostapd.log"
        config.write_text("\n".join([
            "interface="+AP, "driver=nl80211", "ssid=RengokuZ-V11a-L6WB-MCC",
            "hw_mode=a", "channel=36", "ieee80211n=1", "ht_capab=[HT40+]",
            "ieee80211ac=1", "vht_oper_chwidth=1", "vht_oper_centr_freq_seg0_idx=42",
            "wpa=2", "wpa_key_mgmt=WPA-PSK", "rsn_pairwise=CCMP",
            "wpa_passphrase="+secrets.token_hex(24),
            "ignore_broadcast_ssid=0", ""
        ]))
        config.chmod(0o600)
        try:
            cmd("iw","dev",IFACE,"interface","add",AP,"type","__ap")
            created=True
            healthy()
            creation_log=log()
            for pattern in (r"KAI_RSDB v10 create v3 request .*flags=0x6 .*wlc_index=1 explicit=1",
                            r"KAI_RSDB v10 create v3 result ret=0 explicit=1 requested_core=1"):
                if len(re.findall(pattern,creation_log))!=1:
                    raise RuntimeError("explicit creation evidence missing; do not activate AP")
            # Wait for the newly created NM device to finish registration.
            # Never change management state of the primary or any existing interface.
            ap_index=(pathlib.Path("/sys/class/net")/AP/"ifindex").read_text().strip()
            def handover_guard():
                check_sta()
                if (pathlib.Path("/sys/class/net")/AP/"ifindex").read_text().strip()!=ap_index:
                    raise RuntimeError("secondary interface replaced")
                if AP in run("nmcli","-t","-f","DEVICE","connection","show","--active").splitlines():
                    raise RuntimeError("unexpected active AP connection")
            def nm_state():
                handover_guard()
                state=subprocess.run(["nmcli","-g","GENERAL.STATE","device","show",AP],
                                     capture_output=True,text=True,timeout=5)
                print("NM ap0 state:",state.returncode,state.stdout.strip(),state.stderr.strip(),flush=True)
                m=re.match(r"^\s*(\d+)\b",state.stdout)
                return int(m[1]) if state.returncode==0 and m else None
            def supplicant_names():
                props=shlex.split(run("busctl","--system","get-property",
                    "fi.w1.wpa_supplicant1","/fi/w1/wpa_supplicant1",
                    "fi.w1.wpa_supplicant1","Interfaces"))
                if len(props)<2 or props[0]!="ao" or int(props[1])!=len(props)-2:
                    raise RuntimeError("unexpected supplicant Interfaces reply")
                names=[]
                for obj in props[2:]:
                    prop=shlex.split(run("busctl","--system","get-property",
                        "fi.w1.wpa_supplicant1",obj,
                        "fi.w1.wpa_supplicant1.Interface","Ifname"))
                    if len(prop)!=2 or prop[0]!="s":
                        raise RuntimeError("unexpected supplicant Ifname reply")
                    names.append(prop[1])
                print("Existing supplicant interfaces:",names,flush=True)
                return names
            ready=0
            for _ in range(30):
                state=nm_state()
                if state not in (None,10,20,30):
                    raise RuntimeError("unexpected NM state during registration")
                ready=ready+1 if state in (10,30) else 0
                if ready>=4:
                    break
                time.sleep(.5)
            else:
                raise RuntimeError("NM secondary registration did not settle")
            for attempt in range(1,3):
                handover_guard()
                print(f"Request unmanaged ap0 attempt {attempt}/2",flush=True)
                cmd("nmcli","device","set",AP,"managed","no")
                stable=0
                for _ in range(12):
                    state=nm_state()
                    if state not in (10,20,30):
                        raise RuntimeError("unexpected NM state during handover")
                    names=supplicant_names()
                    if IFACE not in names:
                        raise RuntimeError("primary supplicant ownership lost")
                    stable=stable+1 if state==10 and AP not in names else 0
                    if stable>=3:
                        break
                    time.sleep(.5)
                if stable>=3:
                    break
            else:
                raise RuntimeError("NM/supplicant handover failed after two bounded requests")
            print("NM unmanaged and supplicant release verified on three consecutive samples.",flush=True)
            # Prevent auto-created IPv6 link-local address only on this new interface.
            v6=pathlib.Path("/proc/sys/net/ipv6/conf",AP,"disable_ipv6")
            if v6.exists():
                v6.write_text("1\n")
            for family in ("-4","-6"):
                if run("ip",family,"-o","addr","show","dev",AP).strip():
                    raise RuntimeError("unexpected secondary IP configuration")
            def verify_released():
                if nm_state()!=10:
                    raise RuntimeError("NM reclaimed secondary interface")
                names=supplicant_names()
                if IFACE not in names or AP in names:
                    raise RuntimeError("supplicant ownership changed")
            verify_released()
            if not sample("SECONDARY_CREATED",10,9,verify_released):
                raise RuntimeError("connectivity degraded before AP activation")
            print("Secondary AP creation gate passed; hostapd VHT80 configuration selected.",flush=True)
            verify_released()
            with hostlog.open("w") as output:
                proc=subprocess.Popen(["hostapd","-t",str(config)],stdout=output,stderr=subprocess.STDOUT)
                deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    verify_released()
                    data=hostlog.read_text(errors="replace")
                    if proc.poll() is not None or "AP-DISABLED" in data or "Failed to initialize" in data:
                        raise RuntimeError("hostapd setup failed")
                    if "AP-ENABLED" in data:
                        break
                    time.sleep(.5)
                else:
                    raise RuntimeError("hostapd activation timeout")
                def verify_active():
                    if proc.poll() is not None or "AP-DISABLED" in hostlog.read_text(errors="replace"):
                        raise RuntimeError("hostapd stopped unexpectedly")
                    verify_released()
                    check_ap()
                active_connectivity=sample("AP_ACTIVE",20,19,verify_active)
                if scalar("apsta")!=1 or scalar("chanspec")!=expected_spec:
                    raise RuntimeError("firmware baseline changed in MCC")
                check_ap()
                active_pass=active_connectivity
                print(f"L6WB MCC active configuration verified; connectivity_pass={int(active_pass)}",flush=True)
        finally:
            if proc is not None:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        print("hostapd did not stop normally; no forced wireless removal",flush=True)
                        raise RuntimeError("hostapd cleanup timeout")
            if hostlog.exists():
                print("=== TEMPORARY HOSTAPD LOG ===",flush=True)
                print(hostlog.read_text(errors="replace"),flush=True)
            if created:
                healthy()
                if pathlib.Path("/sys/class/net",AP).exists():
                    if AP in run("nmcli","-t","-f","DEVICE","connection","show","--active").splitlines():
                        raise RuntimeError("unexpected active AP profile; do not remove")
                    cmd("iw","dev",AP,"del")
                print("Secondary AP removed; temporary hostapd configuration will be deleted.",flush=True)
    check_sta()
    if interfaces()!=[IFACE]:
        raise RuntimeError("unexpected residual wireless interface")
    recovery_pass=sample("STA_RECOVERY",20,19,check_sta)
    if scalar("apsta")!=1 or scalar("chanspec")!=expected_spec:
        raise RuntimeError("APSTA or STA chanspec not retained after MCC")
    evidence=log()
    for pattern in (r"KAI_RSDB v10 create v3 request .*flags=0x6 .*wlc_index=1 explicit=1",
                    r"KAI_RSDB v10 create v3 result ret=0 explicit=1 requested_core=1",
                    r"KAI_RSDB v5 bss .*enable=0 ret=0",
                    r"KAI_RSDB bsscfg set .*name=interface_remove .*ret=0"):
        count=len(re.findall(pattern,evidence))
        print("Kernel evidence count",count,pattern,flush=True)
        if count!=1:
            raise RuntimeError("missing or unexpected lifecycle evidence")
    ap_ids=set(re.findall(r"KAI_RSDB snapshot stage=start-entry ap_if=(\d+) ap_bss=(\d+) sta_connected=1",evidence))
    if len(ap_ids)!=1:
        raise RuntimeError("missing or ambiguous secondary firmware identity")
    ap_if,ap_bss=map(int,next(iter(ap_ids)))
    if ap_if==0 or ap_bss==0:
        raise RuntimeError("not a secondary firmware interface")
    for stage in ("start-before-ssid","start-after-ssid","start-exit","stop-exit"):
        for idx,bss,spec in ((0,0,expected_spec),(ap_if,ap_bss,ap_expected)):
            pattern=rf"KAI_RSDB state stage={stage} if={idx} bss={bss} name=chanspec ret=0 raw=0x{spec:x}\b"
            if not re.search(pattern,evidence):
                raise RuntimeError("missing exact firmware chandef evidence: "+pattern)
    if "KAI_RSDB v11a down APSTA SET" in evidence:
        raise RuntimeError("unexpected primary restoration during secondary stop")
    healthy()
    if not active_pass or not recovery_pass:
        raise RuntimeError("active/recovery connectivity qualification failed; do not repeat blindly")
    print("L6WB PASS: restored APSTA=1, VHT80 MCC create/start/stop/remove, STA and routes preserved; short gateway qualification passed.",flush=True)

def terminate(signum,frame):
    raise KeyboardInterrupt(f"signal {signum}")

if __name__=="__main__":
    signal.signal(signal.SIGTERM,terminate)
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyboardInterrupt) as exc:
        print("STOP:",exc,file=sys.stderr,flush=True)
        sys.exit(1)
