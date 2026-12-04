# V9 tests A/B — 2026-12-04

Kernel 7.3.6-300.fc45.x86_64; firmware 01-68d7ff80; V9 build run 47122236245, artifact 15732051464. Both tests used the same upstream BSSID, channel 2, 20 MHz, reported signal -47 dBm. No AP active. Other experimental parameters at defaults.

| Metric | A default | B omit in-band wake | B after 30s without test traffic |
|---|---|---|---|
| Host capability | 0x3407 | 0x1407 | not re-read |
| Host advertised | 1 | 0 | not re-read |
| Initial state | 1 | 0 | not re-read |
| Firmware support / control mailbox | 1 / 1 | 1 / 1 | not re-read |
| Internet replies | 30/30 | 30/30 | 29/30 + 1 duplicate |
| RTT average ms | 49.468 | 52.353 | 53.233 |
| RTT max ms | 62.906 | 134.293 | 113.508 |
| RTT mdev ms | 4.774 | 16.813 | 13.831 |

Exactly the 0x2000 host capability bit was removed. No unexpected DS_ENTER_REQ, wake timeout, or firmware trap observed in supplied B logs. PCI runtime status active, suspended time zero, ASPM powersave unchanged. B remains usable; one loss and duplicate after idle do not establish a driver regression. A did not contain matched idle test. Internal firmware sleep is not directly measured. No concurrency or teardown test yet.

Next: establish controlled baseline with gateway and internet probes on a permitted/private upstream, preferably Ethernet recovery available. Test same-channel STA/AP first, no cross-band activation until SCC outcome reviewed. Compare equivalent APSTA and lifecycle configuration with in-band wake on and off before attributing causality. Preserve firmware/calibration/regulatory configuration; no new module build needed for C. Stop if firmware errors, STA loss or unexpected sleep requests occur. No SSID/BSSID or other unique network identifiers included in this record.
