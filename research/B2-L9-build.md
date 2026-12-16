# B2-L9: secondary BSS shutdown

Based on validated B2-L6 commit 1426f8f5c976cb31218a1310a5a47caa9518dd55.
L8 2026-12-16: same-channel 2.4 GHz ch11/20 secondary AP activation
preserved STA and APSTA=1; Wi-Fi-bound HTTPS succeeded during AP operation.
STA lost on stop; SET_AP and WLC_DISASSOC returned -52; APSTA remained 1.
Original STA recovered; cleanup OK. No client traffic tested.
Port only historical V5 BSS disable to existing L6. New kai_bss_stop defaults
off; enable only on qualified hardware/firmware (same L6 exact guard).
Existing security cleanup and common stop completion retained. No new radio
DOWN/UP, no changes to startup, allocation, RSDB, scan, regulatory or
NetworkManager. Selected secondary path returns error on failed prerequisites
or BSS disable rather than falling back to shared-radio reset.
Legacy non-target paths unchanged. A failed stop may require removal/recovery;
do not use as production driver before hardware qualification.
The l9-only.patch isolates the delta from L6; b2-l9.patch includes all changes
against the official 27-patch baseline. Five modules, exact kernel vermagic,
three parameter names and artifact manifest checked in CI.
Koji input payload digests checked; not independent signature attestation.
No install script yet: verify completed artifact and prepare separate L6
rollback, preserving original stock backup and boot args. No local compilation.
Test L8 again with kai_apsta=1 kai_apsta_restore=1 kai_bss_stop=1.
Require same original STA association through stop AND deletion, APSTA=1,
Wi-Fi-bound HTTPS and cleanup. Then test Huawei client authentication and
Wi-Fi-only forwarding, then sustained functional traffic, not benchmarks.
