# Security policy

This project injects a preload library into a vendor navigation process and uses a root SSH credential. Treat both as high-risk capabilities.

## Supported releases

Only the latest tagged research-preview release receives security fixes. Compatibility is restricted to the exact robot and firmware hashes enforced by the preparation tool.

## Reporting

Do not open a public issue containing private keys, robot identity data, private imagery, local addresses, Home Assistant backups, or unredacted logs. Contact the repository maintainer privately; add a security contact before publishing the repository.

## Credential handling

- The Ingress UI accepts an unencrypted private-key file only when no key is configured.
- The upload is size-limited, CSRF-protected, validated with `ssh-keygen`, atomically stored as `/data/robot.id_rsa`, and never logged.
- SSH uses a persistent `known_hosts` file with `StrictHostKeyChecking=accept-new`; users should verify the first recorded fingerprint through an independent trusted connection.
- The key and known-hosts data are included in Home Assistant app backups.
- Removing the app or its data should be treated as credential deletion; revoke the corresponding public key on the robot if compromise is suspected.

## Network exposure

The camera setup and preview UI is available through HA Ingress. The separate MJPEG endpoint is for Home Assistant's internal network and uses Basic Authentication. Keep both endpoints on trusted networks.
