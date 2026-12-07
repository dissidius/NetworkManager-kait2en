#!/usr/bin/env python3
"""Read-only DFS status probe for exact Apple BCM4364; no channel or firmware SET."""
import os
import pathlib
import struct
import subprocess
import sys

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
    assert (name, size) in (("apsta", 4), ("dfs_status_all", 68), ("bcmerror", 4))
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
    for key, value in EXPECTED.items():
        if (DEV / key).read_text().strip() != value:
            raise RuntimeError("device mismatch: " + key)
    if "firmware-version: 01-68d7ff80" not in run("ethtool","-i",IFACE):
        raise RuntimeError("firmware mismatch")
    if run("iw","dev",IFACE,"link").strip() != "Not connected.":
        raise RuntimeError("primary Wi-Fi must be disconnected")
    phy = (pathlib.Path("/sys/class/net") / IFACE / "phy80211").resolve().name
    info = run("iw","phy",phy,"info")
    if "DFS_OFFLOAD" not in info:
        raise RuntimeError("DFS offload not advertised")
    interfaces = run("iw","dev")
    print(interfaces, flush=True)
    if [l.split()[1] for l in interfaces.splitlines() if l.strip().startswith("Interface ")] != [IFACE]:
        raise RuntimeError("unexpected wireless interface; stop")
    print(run("iw","reg","get"), flush=True)
    print("PHY:",phy,flush=True)
    data = query("apsta",4)
    apsta, = struct.unpack("<I",data)
    print(f"Positive control APSTA={apsta}",flush=True)
    if apsta != 1:
        raise RuntimeError("known positive control mismatch; stop")
    # Separate experiment: legacy dfs_status rejected twice; do not retry it.
    try:
        data = query("dfs_status_all",68)
    except FirmwareRejected:
        # Broadcom uses bcmerror as a last-error GET. Other driver requests
        # may race with this query; its result is suggestive, not atomic.
        print("=== BEST-EFFORT LAST FIRMWARE ERROR ===",flush=True)
        try:
            raw = query("bcmerror",4)
            code, = struct.unpack("<i",raw)
            names = {-2:"BADARG",-4:"NOTUP",-6:"NOTAP",-7:"NOTSTA",
                     -14:"BUFTOOSHORT",-23:"UNSUPPORTED",-24:"BADLEN",
                     -25:"NOTREADY",-26:"EPERM",-30:"NOTFOUND",
                     -37:"VERSION",-47:"DISABLED"}
            print(f"candidate last BCME={code} ({names.get(code,'unknown or no error')}); non-atomic",flush=True)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            print("Last-error GET unavailable:",exc,flush=True)
        raise RuntimeError("dfs_status_all rejected; stop")
    version, count = struct.unpack_from("<HH",data)
    print(f"candidate version={version} count={count}",flush=True)
    if version != 1 or count > 4:
        raise RuntimeError("unknown per-core status ABI; stop")
    for i in range(count):
        state,duration,ch,cleared,sub,pad = struct.unpack_from("<IIHHHH",data,4+16*i)
        if state not in STATES:
            raise RuntimeError("unknown per-core state; stop")
        print(f"record={i} state={state} ({STATES.get(state,'UNKNOWN')}) duration_ms={duration} chanspec=0x{ch:04x} cleared=0x{cleared:04x} subtype={sub} pad=0x{pad:04x}",flush=True)
    print("Read-only queries completed; candidate decoding requires review.",flush=True)
    if count == 0:
        print("No per-core records returned in disconnected state.",flush=True)

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print("STOP:",exc, file=sys.stderr,flush=True)
        sys.exit(1)
