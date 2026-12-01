# Contributing

Issues and focused pull requests are welcome, especially independent reproduction on another Xiaomi 1C or firmware build.

Before submitting a change:

1. Remove private keys, tokens, Wi-Fi credentials, serial numbers, device keys, household imagery, and private network details.
2. Do not commit vendor firmware or binaries. Document hashes and extraction steps instead.
3. State what was directly observed, what was inferred, and what remains unverified.
4. Describe the robot state during testing, the failure mode, and the recovery procedure.
5. Run the offline test and syntax commands documented in the root README.

Changes that touch the AVA lifecycle, camera memory, or recovery guards should include a test or a clear explanation of why automated coverage is not practical. Test on real hardware only with the owner's authorization and supervision.
