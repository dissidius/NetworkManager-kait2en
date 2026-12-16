# B2-L10 allocation experiment, build only

Base dfca029f8e49746e32124b7e33f3d0e0bf4b2062. Reapply L6 and L9 unchanged.
This candidate isolates the earlier explicit interface_create v3 WLC index 1
request. Only the reserved name kai-cross is eligible. That name fails closed
while the new parameter is off, if eligibility fails, or if v3 fails.
Other AP names use the original L9 path. The v3 request skips legacy v1/v2
attempts. No changes to AP startup, channel writes, stop, RSDB mode, scans,
NetworkManager or the boot configuration. No claim of firmware placement
or throughput follows from command success. This is an unqualified candidate.

Do not use the old cross test. It creates kai-scc, which uses default allocation.
Review the module parameters, l10-only.patch, SHA256SUMS and CI input hashes
against L9 before any future install. The inherited build records Fedora input
digests and checks RPM integrity, without independent signature attestation.
Do not install or load this artifact as part of the build.
