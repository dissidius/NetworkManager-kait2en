#!/usr/bin/env bash
# GAUTO: auto-router 5 GHz concurrency, SCC on 36-48 or non-overlapping MCC on 36.
# One explicit creation, verify STA before activation; UDP 80M each direction for 20s.
set -Eeuo pipefail
export LC_ALL=C
[[ $EUID == 0 && -n ${SUDO_UID:-} ]] || { echo "Run using sudo from normal user"; exit 1; }
OUT="${1:?pass output directory}"
STA=wlp5s0
AP=ap0
CASE=GAUTO
DS=N; CAP=0x3407; ADV=1; STATE_EXPECT=1
# Distinct SSID for auto-router 5 GHz phone association.
PROFILE=Hotspot-V10-GAUTO
SSID=RengokuZ-V10-GAUTO
MONITOR="$OUT/GAUTO-gateway.txt"
[[ -d "$OUT" && -f "$MONITOR" && ! -L "$MONITOR" && $(stat -c %u "$OUT") == "$SUDO_UID" && $(stat -c %u "$MONITOR") == "$SUDO_UID" ]] || { echo "Use a fresh user-owned directory and GAUTO-gateway.txt"; exit 1; }
IPERF_LOG="$OUT/GAUTO-iperf-server.txt"
[[ -f "$IPERF_LOG" && ! -L "$IPERF_LOG" && $(stat -c %u "$IPERF_LOG") == "$SUDO_UID" ]] || { echo "Precreate user-owned GAUTO-iperf-server.txt"; exit 1; }
DONE_LOG="$OUT/GAUTO-phone-completion.txt"
[[ -f "$DONE_LOG" && ! -L "$DONE_LOG" && $(stat -c %u "$DONE_LOG") == "$SUDO_UID" && ! -s "$DONE_LOG" ]] || { echo "Precreate empty user-owned GAUTO-phone-completion.txt"; exit 1; }
for cmd in iperf3 setpriv python3; do command -v "$cmd" >/dev/null || { echo "Missing $cmd"; exit 1; }; done
SERVER_PID=""
DONE_PID=""
FW_ZONE=""
RULES=()
START=$(date +%s)
echo "=== V10 $CASE HOME LOCAL LINK ==="
date
[[ $(uname -r) == 7.3.6-300.fc45.x86_64 ]] || exit 1
for pair in kai_apsta:Y kai_ap_wlc_index:1 kai_bss_start:0 kai_bss_stop:Y kai_disable_inband_ds:"$DS" kai_rsdb_down:N kai_rsdb_mode:-2 kai_rsdb_probe:N; do
    p=${pair%%:*}; expected=${pair#*:}
    actual=$(cat "/sys/module/brcmfmac/parameters/$p")
    echo "$p=$actual (expected $expected)"
    [[ "$actual" == "$expected" ]] || exit 1
done
channel() { iw dev "$1" info | awk '$1=="channel" {print $2; exit}'; }
STA_INDEX=$(cat "/sys/class/net/$STA/ifindex")
GW=$(ip -4 route show default dev "$STA" | awk 'NR==1 {print $3}')
STA_INFO=$(iw dev "$STA" info)
STA_SPEC=$(awk '$1=="channel" {sub(/^[[:space:]]+/,""); print; exit}' <<< "$STA_INFO")
STA_CHANNEL=$(awk '$1=="channel" {print $2; exit}' <<< "$STA_INFO")
STA_FREQ=$(awk '$1=="channel" {gsub(/[()]/,"",$3); print $3; exit}' <<< "$STA_INFO")
[[ "$STA_FREQ" =~ ^[0-9]+$ && -n "$GW" ]] || { echo "STOP: missing STA frequency or gateway"; exit 1; }
(( STA_FREQ >= 5000 && STA_FREQ < 5900 )) || { echo "STOP: connect to 5 GHz upstream first"; exit 1; }
grep -Eq 'width: (20|40|80) MHz,' <<< "$STA_SPEC" || { echo "STOP: unexpected STA width: $STA_SPEC"; exit 1; }
STA_LINK=$(iw dev "$STA" link)
grep -q '^Connected to' <<< "$STA_LINK" || exit 1
STA_BSSID=$(awk '$1=="Connected" && $2=="to" {print $3; exit}' <<< "$STA_LINK")
[[ -n "$STA_BSSID" ]] || exit 1
echo "Detected STA baseline: $STA_SPEC, gateway $GW, ifindex $STA_INDEX"
STA_WIDTH=$(awk '$1=="channel" {print $6; exit}' <<< "$STA_INFO")
STA_CENTER=$(awk '$1=="channel" {print $9; exit}' <<< "$STA_INFO")
[[ "$STA_CHANNEL" =~ ^[0-9]+$ && "$STA_WIDTH" =~ ^(20|40|80)$ && "$STA_CENTER" =~ ^[0-9]+$ ]] || { echo "STOP: unsupported STA chandef"; exit 1; }
STA_LOW=$((STA_CENTER - STA_WIDTH / 2))
STA_HIGH=$((STA_CENTER + STA_WIDTH / 2))
(( STA_FREQ == 5000 + 5 * STA_CHANNEL && STA_FREQ >= STA_LOW + 10 && STA_FREQ <= STA_HIGH - 10 )) || { echo "STOP: inconsistent STA chandef"; exit 1; }
# Read-only capability evidence. Do not infer DFS AP support from STA association.
echo "=== FULL PHY CAPABILITIES / DFS EVIDENCE ==="
iw phy phy0 info
echo "=== REGULATORY STATE ==="
iw reg get
if [[ "$STA_CHANNEL" =~ ^(36|40|44|48)$ ]]; then
    MODE=SCC
    AP_CHANNEL="$STA_CHANNEL"
    AP_WIDTH="$STA_WIDTH"
    AP_CENTER="$STA_CENTER"
    AP_SPEC="$STA_SPEC"
else
    # Never initiate a DFS AP in this test. The 36-48 block must be disjoint.
    MODE=MCC
    AP_CHANNEL=36
    AP_WIDTH=80
    AP_CENTER=5210
    AP_SPEC="channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz"
    (( STA_LOW >= 5250 || STA_HIGH <= 5170 )) || { echo "STOP: candidate AP overlaps upstream channel block"; exit 1; }
fi
case "$AP_WIDTH" in
    20) COMPONENTS=("$AP_CHANNEL"); [[ "$AP_CENTER" == "$STA_FREQ" ]] || exit 1 ;;
    40)
        case "$AP_CENTER" in
            5190) COMPONENTS=(36 40); [[ "$AP_CHANNEL" =~ ^(36|40)$ ]] || exit 1 ;;
            5230) COMPONENTS=(44 48); [[ "$AP_CHANNEL" =~ ^(44|48)$ ]] || exit 1 ;;
            *) echo "STOP: unexpected 40 MHz center"; exit 1 ;;
        esac ;;
    80) COMPONENTS=(36 40 44 48); [[ "$AP_CENTER" == 5210 ]] || exit 1 ;;
esac
echo "Selected concurrency mode: $MODE"
echo "Upstream chandef: $STA_SPEC"
echo "Requested AP chandef: $AP_SPEC"
echo "DFS AP activation is not attempted by this test."
ap_chandef_matches() {
    local info actual
    info=$(iw dev "$AP" info) || return 1
    actual=$(awk '$1=="channel" {sub(/^[[:space:]]+/,""); print; exit}' <<< "$info")
    [[ "$actual" == "$AP_SPEC" ]]
}
sta_baseline_matches() {
    local info
    info=$(iw dev "$STA" info) || return 1
    local actual link
    actual=$(awk '$1=="channel" {sub(/^[[:space:]]+/,""); print; exit}' <<< "$info")
    link=$(iw dev "$STA" link) || return 1
    [[ "$actual" == "$STA_SPEC" ]] &&
        [[ $(awk '$1=="Connected" && $2=="to" {print $3; exit}' <<< "$link") == "$STA_BSSID" ]] &&
        [[ $(cat "/sys/class/net/$STA/ifindex") == "$STA_INDEX" ]]
}
iw dev "$STA" get power_save | grep -F 'Power save: on' || { echo "STOP: STA power save differs"; exit 1; }
grep -F '[powersave]' /sys/module/pcie_aspm/parameters/policy || { echo "STOP: ASPM differs"; exit 1; }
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
# Require the global AL 5150-5250 MHz rule to permit the selected AP bandwidth
# without DFS or no-IR restrictions. Indoor use only; no regulatory override.
GLOBAL_AL=$(awk '/^global$/ {g=1; next} /^phy#/ {g=0} g {print}' <<< "$REGDOM")
LOW_RULE=$(grep -E '^[[:space:]]*\(5150[[:space:]]*-[[:space:]]*5250[[:space:]]*@[[:space:]]*80\)' <<< "$GLOBAL_AL" || true)
[[ -n "$LOW_RULE" ]] && ! grep -Eiq '(^|[,[:space:]])(DFS|NO-IR|NO_IR|PASSIVE-SCAN)([,[:space:]]|$)' <<< "$LOW_RULE" || { echo "STOP: global non-DFS 80 MHz lower-band rule unavailable"; exit 1; }
echo "$LOW_RULE"
PHY_INFO=$(iw phy phy0 info)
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
if iw dev "$AP" info >/dev/null 2>&1 || nmcli connection show "$PROFILE" >/dev/null 2>&1; then
    echo "STOP: existing interface or profile"; exit 1
fi
PSK="${2:?pass temporary hotspot password as second argument}"
[[ ${#PSK} -ge 8 && ${#PSK} -le 63 ]] || { echo "Invalid passphrase length"; exit 1; }
iw dev
iw dev "$STA" link
ping -I "$STA" -c 10 -W 1 "$GW" || { echo "STOP: upstream gateway unreachable"; exit 1; }
ping -I "$STA" -c 10 -W 2 1.1.1.1 || echo "WARN: internet baseline failed; local test independent"
echo "=== POWER BASELINE ==="
for f in /sys/class/power_supply/*/online; do [[ ! -r "$f" ]] || printf '%s: %s\n' "$f" "$(cat "$f")"; done
command -v tuned-adm >/dev/null && tuned-adm active || true
if command -v kai-power >/dev/null; then echo "kai-power available; unchanged"; fi
ping -D -O -n -I "$STA" -i 0.5 -w 900 "$GW" > "$MONITOR" 2>&1 &
MON_PID=$!

STOP_ATTEMPTED=0
PASSED=0
check_sta() {
    sta_baseline_matches || { echo "STOP: STA channel, width or ifindex changed"; return 1; }
    LINK=$(iw dev "$STA" link) || return 1
    echo "$LINK"
    grep -q '^Connected to' <<< "$LINK" || { echo "STOP: STA disconnected"; return 1; }
}
check_active() {
    check_sta
    AP_INFO=$(iw dev "$AP" info)
    echo "$AP_INFO"
    ap_chandef_matches || { echo "STOP: AP no longer matches requested chandef"; return 1; }
    iw dev "$AP" station dump
    if ping -I "$STA" -c 1 -W 1 "$GW"; then FAILS=0; else FAILS=$((FAILS+1)); fi
    (( FAILS < 3 )) || { echo "STOP: three consecutive gateway failures"; return 1; }
}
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
stop_ap() {
    STOP_ATTEMPTED=1
    local active
    active=$(nmcli -t -f DEVICE connection show --active) || return 1
    if grep -Fxq "$AP" <<< "$active"; then
        nmcli --wait 15 connection down "$PROFILE" || return 1
    fi
    active=$(nmcli -t -f DEVICE connection show --active) || return 1
    if grep -Fxq "$AP" <<< "$active"; then
        echo "STOP: AP still active; no forced removal"; return 1
    fi
    if iw dev "$AP" info >/dev/null 2>&1; then
        iw dev "$AP" del || return 1
        echo "AP removal return: 0"
    fi
    if nmcli connection show "$PROFILE" >/dev/null 2>&1; then
        nmcli connection delete "$PROFILE" || return 1
    fi
    if iw dev "$AP" info >/dev/null 2>&1; then
        echo "STOP: AP remains present"; return 1
    fi
    STOP_ATTEMPTED=0
}
check_cycle_logs() {
    local log creates stops removals
    log=$(journalctl -k -b --since "@$START" --no-pager -o short-monotonic) || return 1
    creates=$(grep -Ec 'KAI_RSDB v10 create v3 result ret=0 explicit=1 requested_core=1' <<< "$log" || true)
    stops=$(grep -Ec 'KAI_RSDB v5 bss .*enable=0 ret=0' <<< "$log" || true)
    removals=$(grep -Ec 'KAI_RSDB bsscfg set .*name=interface_remove .*ret=0' <<< "$log" || true)
    echo "Cumulative kernel evidence: creates=$creates stops=$stops removes=$removals expected=$CYCLE"
    [[ "$creates" == "$CYCLE" && "$stops" == "$CYCLE" && "$removals" == "$CYCLE" ]] || return 1
    if grep -Ei 'brcmf.*(firmware (trap|crash)|axi timeout|dongle trap|device reset|fw crash)' <<< "$log"; then
        echo "STOP: suspected firmware fault"; return 1
    fi
}
cleanup() {
    local rc=$?
    trap - EXIT
    set +e
    stop_services || rc=1
    if (( STOP_ATTEMPTED == 0 )); then
        stop_ap || rc=1
    else
        echo "WARNING: prior teardown failed; no repeated or forced removal"
        rc=1
    fi
    echo "=== FINAL RECOVERY ==="; date --iso-8601=ns
    check_sta || rc=1
    iw dev; nmcli device status
    echo "Original STA index: $STA_INDEX"
    echo "Current STA index: $(cat "/sys/class/net/$STA/ifindex")"
    ping -I "$STA" -c 5 -W 1 "$GW" || rc=1
    ping -I "$STA" -c 3 -W 2 1.1.1.1 || echo "WARN: final internet ping failed"
    kill -INT "$MON_PID" 2>/dev/null
    for _ in {1..10}; do
        kill -0 "$MON_PID" 2>/dev/null || break
        sleep 0.2
    done
    kill -TERM "$MON_PID" 2>/dev/null
    wait "$MON_PID" 2>/dev/null
    echo "=== CONTINUOUS GATEWAY MONITOR ==="; cat "$MONITOR"
    echo "=== TEST KERNEL LOG ==="
    journalctl -k -b --since "@$START" -o short-monotonic --no-pager
    echo "=== NETWORKMANAGER LOG ==="
    journalctl -u NetworkManager -b --since "@$START" --no-pager
    echo "Auto-selected mode: $MODE"
    echo "Auto-router qualification cycles passed: $PASSED/1"
    echo "Test exit status: $rc"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
CYCLE=1
{
    echo "=== CYCLE $CYCLE/1 START ==="; date --iso-8601=ns
    check_sta
    FAILS=0
echo "=== CREATE AP ON CORE 1 ==="
iw dev "$STA" interface add "$AP" type __ap
nmcli device set "$AP" managed yes
echo "=== WAIT FOR NETWORKMANAGER READINESS ==="
READY=0
for _ in {1..40}; do
    STATE=$(nmcli -g GENERAL.STATE device show "$AP" 2>/dev/null || true)
    printf '%s state=%s\n' "$(date --iso-8601=ns)" "$STATE"
    if [[ "$STATE" == "30 (disconnected)" ]]; then READY=1; break; fi
    sleep 0.5
done
[[ "$READY" == 1 ]] || { echo "STOP: AP did not become available"; exit 1; }
iw dev
echo "=== CREATION-ONLY SAFETY GATE BEFORE ACTIVATION ==="
for _ in {1..3}; do
    check_sta
    ping -I "$STA" -c 1 -W 1 "$GW" || { echo "STOP: upstream gateway failed after creation"; exit 1; }
    sleep 1
done
echo "=== CREATION SAFETY GATE PASSED ==="
nmcli connection add type wifi ifname "$AP" con-name "$PROFILE" ssid "$SSID" \
    connection.autoconnect no 802-11-wireless.mode ap 802-11-wireless.band a \
    802-11-wireless.channel "$AP_CHANNEL" 802-11-wireless.channel-width "$AP_WIDTH" wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PSK" \
    ipv4.method shared ipv6.method disabled
echo "=== ACTIVATE HOTSPOT ==="
nmcli --wait 20 connection up "$PROFILE" ifname "$AP"
sta_baseline_matches || { echo "STOP: STA channel, width or interface changed during activation"; exit 1; }
AP_INFO=$(iw dev "$AP" info)
echo "$AP_INFO"
ap_chandef_matches || { echo "STOP: AP width/channel mismatch"; exit 1; }
AP_CIDR=$(ip -4 -o addr show dev "$AP" scope global | awk 'NR==1 {print $4}')
[[ -n "$AP_CIDR" ]] || { echo "STOP: no AP IPv4 address"; exit 1; }
AP_IP=${AP_CIDR%/*}
AP_NET=$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$AP_CIDR")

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

class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def do_POST(self):
        if ipaddress.ip_address(self.client_address[0]) not in network:
            self.send_error(403)
            return
        if self.path != "/gauto/complete":
            self.send_error(404)
            return
        body = b"OK\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        print("GAUTO_PHONE_COMPLETE", flush=True)

with http.server.HTTPServer((sys.argv[1], 5202), Handler) as server:
    print("GAUTO_COMPLETION_READY", flush=True)
    server.serve_forever()
PY
DONE_PID=$!
for _ in {1..20}; do
    kill -0 "$DONE_PID" || { cat "$DONE_LOG"; exit 1; }
    grep -Fxq GAUTO_COMPLETION_READY "$DONE_LOG" && break
    sleep 0.2
done
grep -Fxq GAUTO_COMPLETION_READY "$DONE_LOG" || { echo "STOP: completion listener not ready"; exit 1; }

        [[ "$AP_IP" == "10.42.0.1" ]] || { echo "STOP: unexpected AP IP $AP_IP"; exit 1; }
        echo "=== CONNECT YOUR PHONE: $SSID ==="
        echo "IPERF3 SERVER: $AP_IP port 5201"
        echo "Run 55s phone workload now; completion timeout 150s."
        SECONDS=0
        while (( SECONDS < 150 )); do
            check_active
            kill -0 "$SERVER_PID" && kill -0 "$DONE_PID" || exit 1
            if grep -Fxq GAUTO_PHONE_COMPLETE "$DONE_LOG"; then
                COMPLETED=$(awk '/^[^[]*\[[[:space:]]*[0-9]+\].* (sender|receiver)[[:space:]]*$/ {n++} END {print n+0}' "$IPERF_LOG")
                echo "Completed server summaries: $COMPLETED"
                [[ "$COMPLETED" == 2 ]] || exit 1
                echo "=== PHONE BENCHMARK COMPLETED ==="
                break
            fi
            sleep 2
        done
        grep -Fxq GAUTO_PHONE_COMPLETE "$DONE_LOG" || { echo "STOP: no phone completion"; exit 1; }
        stop_services
    echo "=== CYCLE $CYCLE/1 SAFE SHUTDOWN ==="; date --iso-8601=ns
    stop_ap
    sleep 3
    check_sta
    ping -I "$STA" -c 3 -W 1 "$GW"
    check_cycle_logs
    PASSED=$CYCLE
    echo "=== CYCLE $CYCLE/1 PASS ==="; date --iso-8601=ns
}
unset PSK
echo "=== GAUTO 5 GHz $MODE BENCHMARK COMPLETED ==="
