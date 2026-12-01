# Xiaomi 1C Camera

## Requirements

- Rooted Xiaomi 1C / `dreame.vacuum.mc1808`.
- Vendor firmware `4.3.3_1122` matching the hashes checked by the app.
- Valetudo reachable over the same trusted LAN.
- An unencrypted SSH private key whose public half is already authorized for `root` on the robot.

## Configuration

- **Robot IPv4 address:** the robot's LAN address, not the Home Assistant address.
- **Automatically prepare the camera:** after a robot reboot, wait for two docked/idle observations and then restart AVA once with the camera probe. Disable this for fully manual recovery.
- **Internal camera username/password:** Basic Authentication used only by Home Assistant's MJPEG integration.
- **Recovery acknowledgement:** normally leave unchanged. Increase by one only after inspecting and resolving a `preparation_blocked` incident.

## Importing the SSH key

Start the app and open its Web UI. In **Set robot SSH key**, choose the existing private-key file and select **Validate and store**. The upload:

- is available only through the HA administrator Ingress panel;
- is limited to 16 KiB and protected by a session CSRF token;
- accepts only an unencrypted key understood by `ssh-keygen`;
- is atomically stored as `/data/robot.id_rsa` with mode `0600`;
- is not copied into Options and is never logged.

The first SSH connection records the robot host key in `/data/known_hosts` using `accept-new`. Verify that first fingerprint using an independent trusted connection when possible.

The app checks the supported firmware before deployment. On a first installation it saves and verifies the robot's calibration files in the app's private `/data/private-backup/calibration-baseline.tar`. Keep that directory with your private HA backups. On upgrade from 0.1.0 the app uses the earliest original timestamped archive there. If the backup is missing on an existing installation, or its contents differ, restore the original backup for that robot and investigate before preparing the camera. Calibration archives include the factory calibration image and belong only in private storage.

Manual alternative: place the key at `/addon_configs/<repository>_xiaomi_1c_camera/robot.id_rsa`, start the app once, then remove that import copy after connection succeeds.

## Adding the HA camera entity

Open [MJPEG IP Camera setup](https://my.home-assistant.io/redirect/config_flow_start/?domain=mjpeg). Name it `Xiaomi 1C Camera` and use the following values for installations from this repository:

- MJPEG URL: `http://ba9ea687-xiaomi-1c-camera:8098/stream.mjpeg`
- Still image URL: `http://ba9ea687-xiaomi-1c-camera:8098/snapshot.jpg`
- Username/password: the internal camera credentials from this app's Configuration page.

Home Assistant Core uses these addresses on the internal app network. For a fork or local installation, find the full app ID ending in `_xiaomi_1c_camera` in the app info page URL. Replace its underscores with hyphens. For example, a local installation uses `local-xiaomi-1c-camera`. Keep port 8098 internal.

## Show live video on a dashboard

1. Open the MJPEG integration's entity list and note the assigned `camera.*` ID.
2. Open an editable dashboard, select the pencil, then **Add card** (the **+** in a section for Sections dashboards).
3. Choose **Picture entity**, select the camera, set **Camera view → Live**, then **Save → Done**. Reopen the dashboard to verify that the picture updates.

For the YAML editor, select **Manual** and replace the example entity ID with your own:

```yaml
type: picture-entity
entity: camera.xiaomi_1c_camera
camera_view: live
show_state: false
```

If the app preview works but the card shows a still, check the card's entity ID and live view setting. If the MJPEG form cannot connect, verify the internal hostname and the stream credentials. [繁體中文圖卡設定](https://github.com/hsiangenlinlin/xiaomi-1c-camera/blob/main/README.zh-TW.md#把即時畫面加到-dashboard) · [Picture entity card](https://www.home-assistant.io/dashboards/picture-entity/)

## Runtime behavior

The app installs verified helpers under `/data/xiaomi_1c_camera` on the robot. Frames, leases, locks, and status use `/tmp/xiaomi_1c_camera_runtime` so continuous capture does not write frames to flash. There is one SSH relay and at most eight viewers. No viewer means no relay or frame copying.

Initial preparation or preparation after a reboot restarts AVA and can interrupt navigation. Automatic preparation runs only after two docked/idle checks. A persistent failure latch prevents restart loops.

## Recovery and removal

1. Close the preview and any dashboards showing the live camera.
2. Stop the app and disable its watchdog/autostart if necessary.
3. Restore the original AVA only while the robot is docked, idle, or paused by running the included `session.py unload` workflow from a trusted maintenance environment.
4. Remove the app to delete its private HA data. Revoke its authorized public key on the robot if the private key may have been exposed.

This remains a single-device research preview. Review the repository's validation and security documents before use.
