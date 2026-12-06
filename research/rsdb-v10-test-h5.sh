#!/usr/bin/env bash
# H5: isolate early APSTA initialization. Create only; never activate a BSS.
set -Eeuo pipefail
export LC_ALL=C
[[ $EUID == 0 && -n ${SUDO_UID:-} ]] || exit 1
STA=wlp5s0
AP=ap0
OUT="${1:?output directory}"
MON="$OUT/gateway.txt"
[[ -d "$OUT" && -f "$MON" && ! -L "$MON" && $(stat -c %u "$OUT") == "$SUDO_UID" && $(stat -c %u "$MON") == "$SUDO_UID" ]] || exit 1
[[ $(uname -r) == 7.3.6-300.fc45.x86_64 ]] || exit 1
echo "=== H5 APSTA INITIALIZATION ABLATION (CREATE ONLY) ==="
date --iso-8601=ns
for pair in kai_apsta:N kai_ap_wlc_index:1 kai_bss_start:0 kai_bss_stop:Y kai_disable_inband_ds:N kai_rsdb_down:N kai_rsdb_mode:-2 kai_rsdb_probe:N; do
    p=${pair%%:*}; expected=${pair#*:}
    actual=$(cat "/sys/module/brcmfmac/parameters/$p")
    echo "$p=$actual (expected $expected)"
    [[ "$actual" == "$expected" ]] || exit 1
done
BOOT=$(journalctl -k -b --no-pager)
grep -F 'FWID 01-68d7ff80' <<< "$BOOT" | tail -n 1
NEG=$(grep -F 'KAI_RSDB v9 inband' <<< "$BOOT" | tail -n 1)
echo "$NEG"
[[ "$NEG" == *"host_advertised=1 host_cap=0x3407 state=1"* ]] || exit 1
if grep -F 'KAI_RSDB v4 apsta' <<< "$BOOT"; then
    echo "STOP: early experimental APSTA initialization appeared in this boot"; exit 1
fi
unset BOOT
iw dev "$STA" get power_save | grep -F 'Power save: on'
grep -F '[powersave]' /sys/module/pcie_aspm/parameters/policy
REG=$(iw reg get)
echo "$REG"
grep -Eq '^country AL:' <<< "$REG" || exit 1
REG36=$(iw phy phy0 info | awk '$1=="*" && $4=="[36]" {print; exit}')
echo "$REG36"
[[ -n "$REG36" ]] && ! grep -Eiq 'disabled|no IR|radar detection' <<< "$REG36" || exit 1
STA_INDEX=$(cat "/sys/class/net/$STA/ifindex")
STA_INFO=$(iw dev "$STA" info)
STA_CHANNEL=$(awk '$1=="channel" {print $2; exit}' <<< "$STA_INFO")
GW=$(ip -4 route show default dev "$STA" | awk 'NR==1 {print $3}')
[[ "$STA_CHANNEL" =~ ^([1-9]|1[0-3])$ && -n "$GW" ]] || exit 1
STA_FREQ=$((2407 + 5 * STA_CHANNEL))
STA_SPEC="channel $STA_CHANNEL ($STA_FREQ MHz), width: 20 MHz"
grep -Fq "$STA_SPEC" <<< "$STA_INFO" || exit 1
LINK=$(iw dev "$STA" link)
grep -q '^Connected to' <<< "$LINK" || exit 1
echo "$STA_INFO"; echo "$LINK"
echo "Original STA index: $STA_INDEX"
if iw dev "$AP" info >/dev/null 2>&1; then echo "STOP: ap0 already exists"; exit 1; fi
ping -I "$STA" -c 5 -W 1 "$GW"
START=$(date +%s)
ping -D -O -n -I "$STA" -i 0.5 -w 90 "$GW" > "$MON" 2>&1 &
MON_PID=$!
cleanup() {
    RC=$?
    trap - EXIT
    set +e
    echo "=== CLEANUP ==="; date --iso-8601=ns
    if iw dev "$AP" info >/dev/null 2>&1; then
        ACTIVE=$(nmcli -t -f DEVICE connection show --active)
        if [[ $? == 0 ]] && ! grep -Fxq "$AP" <<< "$ACTIVE"; then
            iw dev "$AP" del
            REMOVE_RC=$?
            echo "AP removal return: $REMOVE_RC"
            (( REMOVE_RC == 0 )) || RC=1
        else
            echo "STOP: AP active or state unknown; no forced removal"; RC=1
        fi
    fi
    sleep 3
    echo "=== RECOVERY ==="
    iw dev; iw dev "$STA" link
    CURRENT=$(cat "/sys/class/net/$STA/ifindex")
    echo "Current STA index: $CURRENT"
    [[ "$CURRENT" == "$STA_INDEX" ]] || RC=1
    INFO=$(iw dev "$STA" info)
    grep -Fq "$STA_SPEC" <<< "$INFO" || RC=1
    ping -I "$STA" -c 5 -W 1 "$GW" || RC=1
    ping -I "$STA" -c 3 -W 2 1.1.1.1 || echo "WARN: internet recovery ping failed"
    kill -INT "$MON_PID" 2>/dev/null
    wait "$MON_PID" 2>/dev/null
    echo "=== GATEWAY MONITOR ==="; cat "$MON"
    echo "=== TEST KERNEL LOG ==="; journalctl -k -b --since "@$START" -o short-monotonic --no-pager
    echo "=== NETWORKMANAGER LOG ==="; journalctl -u NetworkManager -b --since "@$START" --no-pager
    echo "H5 diagnostic exit status: $RC"
    exit "$RC"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "=== ONE EXPLICIT CORE 1 AP CREATION ATTEMPT ==="
RC=0
timeout 20 iw dev "$STA" interface add "$AP" type __ap || RC=$?
echo "AP creation return: $RC"
if (( RC != 0 )); then
    echo "Creation refused or failed; no retry, fallback request or activation"
else
    iw dev "$AP" info
fi
for _ in {1..4}; do
    echo "=== STA CHECK ==="; date --iso-8601=ns
    INFO=$(iw dev "$STA" info)
    LINK=$(iw dev "$STA" link)
    echo "$INFO"; echo "$LINK"
    grep -Fq "$STA_SPEC" <<< "$INFO" || exit 1
    grep -q '^Connected to' <<< "$LINK" || exit 1
    [[ $(cat "/sys/class/net/$STA/ifindex") == "$STA_INDEX" ]] || exit 1
    ping -I "$STA" -c 1 -W 1 "$GW" || exit 1
    sleep 2
done
echo "=== CREATION-ONLY DIAGNOSTIC COMPLETED ==="
# Refusal is an expected observation, not a passed AP creation.
