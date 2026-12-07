#!/usr/bin/env bash
# J2 Ethernet-backed AP: local workload and separate IPv4 HTTPS forwarding checks.
set -Eeuo pipefail
export LC_ALL=C
CASE=J2-ETH
SERVER=10.42.0.1
EXPECTED_SSID=RengokuZ-V10-J2-ETH
OUT="$(mktemp -d "$HOME/storage/downloads/$CASE-XXXXXX")"
echo "Output directory: $OUT"
exec > >(tee "$OUT/$CASE-iperf-client.txt") 2>&1
LOCAL_IP=""
PING_PID=""
SUCCESS=0
cleanup() {
    local rc=$? endpoint
    trap - EXIT
    set +e
    if [[ -n "$PING_PID" ]]; then
        kill -TERM "$PING_PID" 2>/dev/null || true
        wait "$PING_PID" 2>/dev/null || true
    fi
    if [[ "$SUCCESS" != 1 && -n "$LOCAL_IP" ]]; then
        curl --noproxy "*" --interface "$LOCAL_IP" -fsS --max-time 3 -X POST "http://$SERVER:5202/j2/abort" || true
    fi
    termux-wake-unlock || true
    echo "Android test exit status: $rc"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
termux-wake-lock
touch "$OUT/$CASE-local-ping.txt"
echo "=== HOTSPOT CONNECTION VERIFICATION ==="; date
echo "Expected SSID: $EXPECTED_SSID"
if command -v termux-wifi-connectioninfo >/dev/null; then
    WIFI_INFO=$(timeout 3s termux-wifi-connectioninfo 2>/dev/null || true)
    echo "$WIFI_INFO"
    ACTUAL_SSID=$(sed -nE 's/.*"ssid"[[:space:]]*:[[:space:]]*"([^"]+)".*/\1/p' <<< "$WIFI_INFO" | head -n 1)
    if [[ -n "$ACTUAL_SSID" && "$ACTUAL_SSID" != "<unknown ssid>" && "$ACTUAL_SSID" != "$EXPECTED_SSID" ]]; then
        echo "STOP: Wrong SSID: $ACTUAL_SSID"; exit 1
    fi
fi
VERIFY=$(curl --noproxy "*" -fsS --connect-timeout 2 --max-time 4 -w '\n%{local_ip}\n' "http://$SERVER:5202/j2/verify") || { echo "STOP: Cannot reach verification endpoint"; exit 1; }
echo "$VERIFY"
CANDIDATE_IP=$(tail -n 1 <<< "$VERIFY")
grep -Fxq J2_HOTSPOT_VERIFIED <<< "$VERIFY" || exit 1
[[ "$CANDIDATE_IP" =~ ^10\.42\.0\.[0-9]{1,3}$ && "$CANDIDATE_IP" != "$SERVER" ]] || { echo "STOP: Wrong source IP"; exit 1; }
LOCAL_IP="$CANDIDATE_IP"
echo "Verified hotspot IP: $LOCAL_IP"
check_forwarding() {
    local phase=$1 result
    echo "=== HTTPS FORWARDING CHECK: $phase ==="; date
    result=$(curl -4 --noproxy "*" --interface "$LOCAL_IP" --connect-timeout 4 --max-time 8 -sS -o /dev/null -w 'http=%{http_code} local=%{local_ip} remote=%{remote_ip}\n' https://connectivitycheck.gstatic.com/generate_204) || { echo "STOP: HTTPS forwarding probe failed"; return 1; }
    echo "$result"
    [[ "$result" == "http=204 local=$LOCAL_IP remote="* ]] || { echo "STOP: unexpected forwarding probe response"; return 1; }
}
check_forwarding BEFORE
echo "=== LOGGED FIVE-SECOND WARM-UP ==="; date
ping -D -I "$LOCAL_IP" -c 6 -i 1 -w 7 "$SERVER" || true
echo "=== WARM-UP COMPLETE ==="; date
echo "=== IDLE CONNECTIVITY SAFETY GATE ==="; date
GATE=$(ping -I "$LOCAL_IP" -c 5 -W 1 "$SERVER" || true)
echo "$GATE"
grep -Eq "5 packets transmitted, 5 received," <<< "$GATE" || { echo "STOP: Idle packet loss"; exit 1; }
awk -F/ '/^rtt / {found=1; ok=($6<=100)} END {exit !(found && ok)}' <<< "$GATE" || { echo "STOP: Idle latency above limit"; exit 1; }
echo "=== IDLE SAFETY GATE PASSED ==="
ping -D -I "$LOCAL_IP" -i 0.5 -c 94 -w 50 "$SERVER" > "$OUT/$CASE-local-ping.txt" 2>&1 &
PING_PID=$!
echo "=== UDP DOWNLOAD 80 Mbps ==="; date
timeout 30s iperf3 -B "$LOCAL_IP" -c "$SERVER" -u -b 80M -R -t 20
sleep 3
echo "=== UDP UPLOAD 80 Mbps ==="; date
timeout 30s iperf3 -B "$LOCAL_IP" -c "$SERVER" -u -b 80M -t 20
echo "=== IDLE RECOVERY ==="; date; sleep 3
wait "$PING_PID"
PING_PID=""
echo "=== PING LOG CLOSED ==="
check_forwarding AFTER
echo "=== SEND COMPLETION ==="; date
ACK=$(curl --noproxy "*" --interface "$LOCAL_IP" -fsS --max-time 5 -X POST "http://$SERVER:5202/j2/complete")
[[ "$ACK" == OK ]] || { echo "STOP: Unexpected completion response"; exit 1; }
SUCCESS=1
echo "=== ANDROID QUALIFICATION COMPLETED ==="; date
