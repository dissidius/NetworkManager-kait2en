#!/usr/bin/env bash
# V10 E1 retry: bounded NetworkManager readiness check, user-owned logs.
# Run with sudo, passing a fresh user-created directory containing gateway.txt.
# E1 first attempt: activate failed 9.9 ms before unavailable -> disconnected.
set -Eeuo pipefail
export LC_ALL=C
[[ $EUID == 0 && -n ${SUDO_UID:-} ]] || { echo "Run using sudo from normal user"; exit 1; }
OUT="${1:?pass output directory}"
STA=wlp5s0
AP=ap0
PROFILE=Hotspot-V10-E1
SSID=RengokuZ-V10-E1
MONITOR="$OUT/gateway.txt"
[[ -d "$OUT" && -f "$MONITOR" && ! -L "$MONITOR" && $(stat -c %u "$OUT") == "$SUDO_UID" && $(stat -c %u "$MONITOR") == "$SUDO_UID" ]] || { echo "Use a fresh user-owned directory and gateway.txt"; exit 1; }
START=$(date +%s)
echo "=== V10 E1 RETRY ==="
date
[[ $(uname -r) == 7.3.6-300.fc45.x86_64 ]] || exit 1
for pair in kai_apsta:Y kai_ap_wlc_index:1 kai_bss_start:0 kai_bss_stop:Y kai_disable_inband_ds:Y kai_rsdb_down:N kai_rsdb_mode:-2 kai_rsdb_probe:Y; do
    p=${pair%%:*}; expected=${pair#*:}
    actual=$(cat "/sys/module/brcmfmac/parameters/$p")
    echo "$p=$actual (expected $expected)"
    [[ "$actual" == "$expected" ]] || exit 1
done
channel() { iw dev "$1" info | awk '$1=="channel" {print $2; exit}'; }
STA_INDEX=$(cat "/sys/class/net/$STA/ifindex")
GW=$(ip -4 route show default dev "$STA" | awk 'NR==1 {print $3}')
[[ $(channel "$STA") == 2 && -n "$GW" ]] || { echo "STOP: unexpected STA configuration"; exit 1; }
iw reg get
REG=$(iw phy phy0 info | awk '$1=="*" && $4=="[36]" {print; exit}')
echo "$REG"
[[ -n "$REG" ]] && ! grep -Eiq 'disabled|no IR|radar detection' <<< "$REG" || { echo "STOP: channel 36 unavailable"; exit 1; }
if iw dev "$AP" info >/dev/null 2>&1 || nmcli connection show "$PROFILE" >/dev/null 2>&1; then
    echo "STOP: existing interface or profile"; exit 1
fi
PSK="${2:?pass temporary hotspot password as second argument}"
[[ ${#PSK} -ge 8 && ${#PSK} -le 63 ]] || { echo "Invalid passphrase length"; exit 1; }
iw dev
iw dev "$STA" link
ping -I "$STA" -c 10 -W 1 "$GW"
ping -I "$STA" -c 10 -W 2 1.1.1.1
ping -D -O -n -I "$STA" -i 0.5 -w 900 "$GW" > "$MONITOR" 2>&1 &
MON_PID=$!
cleanup() {
    RC=$?
    trap - EXIT
    set +e
    echo "=== SHUTDOWN ==="; date --iso-8601=ns
    echo "Test exit status: $RC"
    ACTIVE=$(nmcli -t -f DEVICE connection show --active)
    if grep -Fxq "$AP" <<< "$ACTIVE"; then
        nmcli --wait 15 connection down "$PROFILE"
    fi
    if ACTIVE=$(nmcli -t -f DEVICE connection show --active) && ! grep -Fxq "$AP" <<< "$ACTIVE"; then
        if iw dev "$AP" info >/dev/null 2>&1; then
            iw dev "$AP" del
            echo "AP removal return: $?"
        fi
        if nmcli connection show "$PROFILE" >/dev/null 2>&1; then
            nmcli connection delete "$PROFILE"
        fi
    else
        echo "WARNING: AP active or state unknown; no forced removal"
    fi
    sleep 15
    echo "=== RECOVERY ==="
    iw dev; iw dev "$STA" link; nmcli device status
    echo "Original STA index: $STA_INDEX"
    echo "Current STA index: $(cat "/sys/class/net/$STA/ifindex")"
    ping -I "$STA" -c 15 -W 1 "$GW"
    ping -I "$STA" -c 15 -W 2 1.1.1.1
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
    exit "$RC"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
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
[[ $(channel "$STA") == 2 && $(cat "/sys/class/net/$STA/ifindex") == "$STA_INDEX" ]] || exit 1
nmcli connection add type wifi ifname "$AP" con-name "$PROFILE" ssid "$SSID" \
    connection.autoconnect no 802-11-wireless.mode ap 802-11-wireless.band a \
    802-11-wireless.channel 36 wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PSK" \
    ipv4.method shared ipv6.method disabled
unset PSK
echo "=== ACTIVATE HOTSPOT ==="
nmcli --wait 20 connection up "$PROFILE" ifname "$AP"
echo "=== CONNECT YOUR PHONE: $SSID ==="
FAILS=0
SAMPLE=0
SECONDS=0
while (( SECONDS < 600 )); do
    SAMPLE=$((SAMPLE+1))
    echo "=== SAMPLE $SAMPLE | ELAPSED ${SECONDS}s ==="; date --iso-8601=ns
    LINK=$(iw dev "$STA" link 2>&1)
    echo "$LINK"; iw dev "$AP" info
    [[ $(channel "$STA") == 2 && $(channel "$AP") == 36 ]] || { echo "STOP: channel migration"; exit 1; }
    grep -q '^Connected to' <<< "$LINK" || { echo "STOP: STA disconnected"; exit 1; }
    [[ $(cat "/sys/class/net/$STA/ifindex") == "$STA_INDEX" ]] || { echo "STOP: STA recreated"; exit 1; }
    if ping -I "$STA" -c 1 -W 1 "$GW"; then FAILS=0; else FAILS=$((FAILS+1)); fi
    (( FAILS < 3 )) || { echo "STOP: three consecutive gateway failures"; exit 1; }
    if (( SAMPLE % 6 == 0 )); then ping -I "$STA" -c 3 -W 1 1.1.1.1 || true; uptime; fi
    iw dev "$AP" station dump
    sleep 5
done
echo "=== 10-MINUTE STABILITY TEST COMPLETED ==="
