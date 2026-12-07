#!/usr/bin/env bash
# J1: primary interface standalone AP, no upstream connection; normal 80M D/U 20s.
set -Eeuo pipefail
export LC_ALL=C
[[ $EUID == 0 && -n ${SUDO_UID:-} ]] || { echo "Run using sudo from normal user"; exit 1; }
OUT="${1:?pass output directory}"
STA=wlp5s0
AP=wlp5s0
CASE=J1-APONLY
DS=N; CAP=0x3407; ADV=1; STATE_EXPECT=1
# Distinct SSID for standalone primary AP association.
PROFILE=Hotspot-V10-$CASE
SSID=RengokuZ-V10-$CASE
MONITOR="$OUT/$CASE-state.txt"
[[ -d "$OUT" && -f "$MONITOR" && ! -L "$MONITOR" && $(stat -c %u "$OUT") == "$SUDO_UID" && $(stat -c %u "$MONITOR") == "$SUDO_UID" ]] || { echo "Use a fresh user-owned directory and $CASE-state.txt"; exit 1; }
IPERF_LOG="$OUT/$CASE-iperf-server.txt"
[[ -f "$IPERF_LOG" && ! -L "$IPERF_LOG" && $(stat -c %u "$IPERF_LOG") == "$SUDO_UID" ]] || { echo "Precreate user-owned $CASE-iperf-server.txt"; exit 1; }
DONE_LOG="$OUT/$CASE-phone-completion.txt"
[[ -f "$DONE_LOG" && ! -L "$DONE_LOG" && $(stat -c %u "$DONE_LOG") == "$SUDO_UID" && ! -s "$DONE_LOG" ]] || { echo "Precreate empty user-owned $CASE-phone-completion.txt"; exit 1; }
for cmd in iperf3 setpriv python3; do command -v "$cmd" >/dev/null || { echo "Missing $cmd"; exit 1; }; done
SERVER_PID=""
DONE_PID=""
FW_ZONE=""
RULES=()
START=$(date +%s)
echo "=== V10 $CASE HOME LOCAL LINK ==="
date
[[ $(uname -r) == 7.3.6-300.fc45.x86_64 ]] || exit 1
for pair in kai_apsta:Y kai_ap_wlc_index:-1 kai_bss_start:0 kai_bss_stop:Y kai_disable_inband_ds:"$DS" kai_rsdb_down:N kai_rsdb_mode:-2 kai_rsdb_probe:N; do
    p=${pair%%:*}; expected=${pair#*:}
    actual=$(cat "/sys/module/brcmfmac/parameters/$p")
    echo "$p=$actual (expected $expected)"
    [[ "$actual" == "$expected" ]] || exit 1
done

BOOTLOG=$(journalctl -k -b --no-pager)
grep -F 'FWID 01-68d7ff80' <<< "$BOOTLOG" | tail -n 1
NEG=$(grep -F 'KAI_RSDB v9 inband' <<< "$BOOTLOG" | tail -n 1)
echo "$NEG"
[[ "$NEG" == *"host_advertised=$ADV host_cap=$CAP state=$STATE_EXPECT"* ]] || { echo "STOP: unexpected in-band negotiation"; exit 1; }
unset BOOTLOG
echo "=== REGULATORY PREFLIGHT ==="
REGDOM=$(iw reg get)
echo "$REGDOM"
grep -Eq '^country AL:' <<< "$REGDOM" || { echo "STOP: set actual Albanian regulatory domain first"; exit 1; }
PHY_INFO=$(iw phy phy0 info)
COMPONENTS=(36 40 44 48)
AP_WIDTH=80
AP_CHANNEL=36
AP_SPEC="channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz"
for CH in "${COMPONENTS[@]}"; do
    CH_REG=$(awk -v ch="[$CH]" '$1=="*" && $4==ch {print; exit}' <<< "$PHY_INFO")
    echo "$CH_REG"
    [[ -n "$CH_REG" ]] && ! grep -Eiq 'disabled|no IR|radar detection' <<< "$CH_REG" || { echo "STOP: channel $CH unavailable for AP"; exit 1; }
    if [[ "$AP_WIDTH" == 80 ]]; then
        ! grep -Eiq 'no 80MHz|no 80 MHz' <<< "$CH_REG" || exit 1
    fi
    if [[ "$AP_WIDTH" == 40 ]]; then
        if [[ "$CH" == "${COMPONENTS[0]}" ]]; then
            ! grep -Eiq 'no HT40\+' <<< "$CH_REG" || exit 1
        else
            ! grep -Eiq 'no HT40-' <<< "$CH_REG" || exit 1
        fi
    fi
done

[[ ! -e /sys/class/net/ap0 ]] || { echo "STOP: secondary AP exists"; exit 1; }
! nmcli connection show "$PROFILE" >/dev/null 2>&1 || { echo "STOP: test profile exists"; exit 1; }
PSK="${2:?pass temporary password}"
[[ ${#PSK} -ge 8 && ${#PSK} -le 63 ]] || exit 1
ORIGINAL_UUID=$(nmcli -t -f UUID,DEVICE connection show --active | awk -F: '$2=="wlp5s0" {print $1; exit}')
[[ "$ORIGINAL_UUID" =~ ^[0-9a-fA-F-]{36}$ ]] || { echo "STOP: connect to normal upstream Wi-Fi first"; exit 1; }
STA_LINK=$(iw dev "$STA" link)
echo "$STA_LINK"
grep -q '^Connected to' <<< "$STA_LINK" || { echo "STOP: no active STA association"; exit 1; }
STA_INDEX=$(cat "/sys/class/net/$STA/ifindex")
echo "Saved STA profile: $ORIGINAL_UUID, ifindex $STA_INDEX"
# Require no other active default route before disrupting Wi-Fi.
for family in -4 -6; do
    ROUTES=$(ip "$family" route show default)
    echo "$ROUTES"
    if grep -vE '(^$| dev wlp5s0( |$))' <<< "$ROUTES" | grep -q .; then echo "STOP: other upstream route present; disconnect Ethernet/VPN"; exit 1; fi
done
PASSED=0
PROFILE_CREATED=0
DISCONNECT_ATTEMPTED=0
stop_services() {
    local rc=0 pid rule
    for pid in "$SERVER_PID" "$DONE_PID"; do
        if [[ -n "$pid" ]]; then
            kill -TERM "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
    SERVER_PID=""; DONE_PID=""
    for rule in "${RULES[@]}"; do
        firewall-cmd --zone="$FW_ZONE" --remove-rich-rule="$rule" || rc=1
    done
    RULES=()
    return "$rc"
}

fault() {
    local log
    log=$(journalctl -k -b --since "@$START" --no-pager) || return 0
    grep -Ei 'Firmware has halted or crashed|Ucode asserted|TRAP [0-9]+\(|axi timeout|bus is down\. we have nothing' <<< "$log"
}
check_active() {
    local info actual stats failures
    info=$(iw dev "$AP" info) || return 1
    actual=$(awk '$1=="channel" {sub(/^[[:space:]]+/,""); print; exit}' <<< "$info")
    [[ "$actual" == "$AP_SPEC" ]] && grep -Eq '^[[:space:]]*type AP$' <<< "$info" || { echo "STOP: unexpected AP chandef/type"; return 1; }
    [[ $(cat "/sys/class/net/$AP/ifindex") == "$STA_INDEX" ]] || return 1
    [[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]] || { echo "STOP: unexpected upstream route"; return 1; }
    stats=$(iw dev "$AP" station dump) || return 1
    { date --iso-8601=ns; echo "$info"; echo "$stats"; ip -4 route; } | tee -a "$MONITOR"
    failures=$(awk '$1=="tx" && $2=="failed:" {n+=$3} END {print n+0}' <<< "$stats")
    (( failures < 25 )) || { echo "STOP: AP TX failures $failures"; return 1; }
    if fault; then echo "STOP: firmware fault or log inaccessible"; return 1; fi
}
cleanup() {
    local rc=$?
    trap - EXIT
    set +e
    stop_services || rc=1
    echo "=== PRIMARY AP SHUTDOWN AND STA RESTORATION ==="
    if fault; then
        echo "STOP: firmware fault or unavailable logs; no further interface operations; reboot may be needed"
        rc=1
    else
        local safe=1 active
        if (( PROFILE_CREATED )); then
            active=$(nmcli -t -f NAME,DEVICE connection show --active)
            if grep -Fxq "$PROFILE:$AP" <<< "$active"; then
                nmcli --wait 20 connection down "$PROFILE" || safe=0
            fi
            if (( safe )); then nmcli connection delete "$PROFILE" || safe=0; fi
        fi
        if (( safe && DISCONNECT_ATTEMPTED )); then
            nmcli --wait 30 connection up uuid "$ORIGINAL_UUID" ifname "$STA" || safe=0
            if (( safe )); then
                iw dev "$STA" link
                iw dev "$STA" link | grep -q '^Connected to' || safe=0
                [[ $(cat "/sys/class/net/$STA/ifindex") == "$STA_INDEX" ]] || safe=0
                GW=$(ip -4 route show default dev "$STA" | awk 'NR==1 {print $3}')
                if [[ -n "$GW" ]]; then ping -I "$STA" -c 5 -W 1 "$GW" || safe=0; else safe=0; fi
            fi
        fi
        (( safe )) || rc=1
    fi
    iw dev; nmcli device status; ip -4 route
    echo "=== TEST KERNEL LOG ==="
    journalctl -k -b --since "@$START" -o short-monotonic --no-pager
    echo "=== NETWORKMANAGER LOG ==="
    journalctl -u NetworkManager -b --since "@$START" --no-pager
    echo "Standalone workload passed: $PASSED/1"
    echo "Test exit status: $rc"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "=== DISCONNECT UPSTREAM WIFI ==="
DISCONNECT_ATTEMPTED=1
nmcli --wait 20 device disconnect "$STA"
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]] || { echo "STOP: upstream default route remains"; exit 1; }
nmcli connection add type wifi ifname "$AP" con-name "$PROFILE" ssid "$SSID" \
    connection.autoconnect no 802-11-wireless.mode ap 802-11-wireless.band a \
    802-11-wireless.channel 36 802-11-wireless.channel-width 80 wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PSK" \
    ipv4.method shared ipv6.method disabled
PROFILE_CREATED=1
echo "=== ACTIVATE PRIMARY AP ==="
nmcli --wait 20 connection up "$PROFILE" ifname "$AP"
check_active
AP_CIDR=$(ip -4 -o addr show dev "$AP" scope global | awk 'NR==1 {print $4}')
[[ -n "$AP_CIDR" ]] || { echo "STOP: no AP IPv4 address"; exit 1; }
AP_IP=${AP_CIDR%/*}
AP_NET=$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$AP_CIDR")
[[ "$AP_IP" == 10.42.0.1 && "$AP_NET" == 10.42.0.0/24 ]] || { echo "STOP: unexpected hotspot subnet"; exit 1; }

if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
    FW_ZONE=$(firewall-cmd --get-zone-of-interface="$AP" 2>/dev/null || true)
    if [[ -z "$FW_ZONE" || "$FW_ZONE" == "no zone" ]]; then
        FW_ZONE=$(firewall-cmd --get-default-zone)
    fi
    for pair in 5201:tcp 5201:udp 5202:tcp; do
        port=${pair%%:*}; proto=${pair#*:}
        rule="rule family=\"ipv4\" source address=\"$AP_NET\" destination address=\"$AP_IP\" port port=\"$port\" protocol=\"$proto\" accept"
        if ! firewall-cmd --zone="$FW_ZONE" --query-rich-rule="$rule" >/dev/null 2>&1; then
            firewall-cmd --zone="$FW_ZONE" --add-rich-rule="$rule" --timeout=900
            RULES+=("$rule")
        fi
    done
fi
setpriv --reuid="$SUDO_UID" --regid="$SUDO_GID" --clear-groups \
    iperf3 -s -B "$AP_IP" -p 5201 --forceflush --timestamps > "$IPERF_LOG" 2>&1 &
SERVER_PID=$!
sleep 1
kill -0 "$SERVER_PID" || { cat "$IPERF_LOG"; exit 1; }
# Unprivileged, AP-bound HTTP listener. It only acknowledges completion,
# never executes commands, reads files, or accepts traffic from outside AP subnet.
setpriv --reuid="$SUDO_UID" --regid="$SUDO_GID" --clear-groups \
    python3 -u - "$AP_IP" "$AP_NET" > "$DONE_LOG" 2>&1 <<'PY' &
import http.server
import ipaddress
import sys

network = ipaddress.ip_network(sys.argv[2])
verified_peers = set()

class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def do_GET(self):
        peer = self.client_address[0]
        if ipaddress.ip_address(peer) not in network:
            self.send_error(403)
            return
        if self.path != "/j1/verify":
            self.send_error(404)
            return
        verified_peers.add(peer)
        body = b"J1_HOTSPOT_VERIFIED\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        print("J1_VERIFIED_PEER " + peer, flush=True)

    def do_POST(self):
        if ipaddress.ip_address(self.client_address[0]) not in network:
            self.send_error(403)
            return
        if self.path not in ("/j1/complete", "/j1/abort"):
            self.send_error(404)
            return
        if self.client_address[0] not in verified_peers:
            self.send_error(403)
            return
        body = b"OK\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        print("J1_PHONE_ABORT" if self.path.endswith("/abort") else "J1_PHONE_COMPLETE", flush=True)

with http.server.HTTPServer((sys.argv[1], 5202), Handler) as server:
    print("J1_COMPLETION_READY", flush=True)
    server.serve_forever()
PY
DONE_PID=$!
for _ in {1..20}; do
    kill -0 "$DONE_PID" || { cat "$DONE_LOG"; exit 1; }
    grep -Fxq J1_COMPLETION_READY "$DONE_LOG" && break
    sleep 0.2
done
grep -Fxq J1_COMPLETION_READY "$DONE_LOG" || { echo "STOP: completion listener not ready"; exit 1; }

        [[ "$AP_IP" == "10.42.0.1" ]] || { echo "STOP: unexpected AP IP $AP_IP"; exit 1; }
        echo "=== CONNECT YOUR PHONE: $SSID ==="
        echo "IPERF3 SERVER: $AP_IP port 5201"
        echo "Run verified and source-bound 80 Mbps phone qualification now; completion timeout 150s."
        SECONDS=0
        while (( SECONDS < 150 )); do
            check_active
            kill -0 "$SERVER_PID" && kill -0 "$DONE_PID" || exit 1
            if grep -Fxq J1_PHONE_ABORT "$DONE_LOG"; then
                echo "STOP: phone diagnostic failed"; exit 1
            fi
            if grep -Fxq J1_PHONE_COMPLETE "$DONE_LOG"; then
                COMPLETED=$(awk '/^[^[]*\[[[:space:]]*[0-9]+\].* (sender|receiver)[[:space:]]*$/ {n++} END {print n+0}' "$IPERF_LOG")
                echo "Completed server summaries: $COMPLETED"
                [[ "$COMPLETED" == 2 ]] || exit 1
                echo "=== PHONE BENCHMARK COMPLETED ==="
                break
            fi
            sleep 1
        done
        grep -Fxq J1_PHONE_COMPLETE "$DONE_LOG" || { echo "STOP: no phone completion"; exit 1; }
        stop_services

PASSED=1
unset PSK
echo "=== J1 STANDALONE BENCHMARK COMPLETED ==="
