# Xiaomi 1C Camera

English | [繁體中文](README.zh-TW.md)

Experimental, unofficial camera extraction and Home Assistant integration for the Xiaomi 1C / `dreame.vacuum.mc1808` (MR133).

> **Research preview.** Validated on one robot running firmware `4.3.3_1122`. Loading the camera probe restarts the vendor AVA navigation process. A defect may interrupt navigation or require manual recovery. This is an unofficial community project; product and project names are used only to identify compatibility.

## Add to Home Assistant

Use Home Assistant OS with the app store. The button opens your own Home Assistant with the repository URL filled in. Confirm **Add**, then select **Xiaomi 1C Camera → Install**. If you already have the previous version, update the existing app. Its MJPEG entity and cards keep the same URLs.

[![Open your Home Assistant instance and add this repository](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fhsiangenlinlin%2Fxiaomi-1c-camera)

1. In the app's **Configuration** tab, enter the robot's IPv4 address and choose a username and password for the internal camera stream.
2. Start the app and open its Web UI. Select the existing, unencrypted SSH private key that can log in to the robot as `root`. The app validates the key and stores it as `/data/robot.id_rsa` with mode `0600`, keeping it out of Options and logs.
3. Start viewing in the Web UI and confirm that you can see the robot's grayscale image. You can now put the same feed on a dashboard.

Advanced users may instead place the key manually at `/addon_configs/<repository>_xiaomi_1c_camera/robot.id_rsa`, restart the app, and remove the import copy after a successful connection.

## Add the live camera to a dashboard

**Create the camera entity.** If you already have a `camera.*` entity for this feed, skip to the card. Otherwise open [MJPEG IP Camera setup](https://my.home-assistant.io/redirect/config_flow_start/?domain=mjpeg), or select **Settings → Devices & services → Add integration → MJPEG IP Camera**.

| Field | Value for the repository linked above |
|---|---|
| Name | `Xiaomi 1C Camera` |
| MJPEG URL | `http://ba9ea687-xiaomi-1c-camera:8098/stream.mjpeg` |
| Still Image URL | `http://ba9ea687-xiaomi-1c-camera:8098/snapshot.jpg` |
| Username and password | The camera credentials you chose in the app's Configuration tab |

Home Assistant reaches those URLs over its internal network. If you installed from a fork or as a local app, find the full ID ending in `_xiaomi_1c_camera` in the app info page URL. Replace its underscores with hyphens and use that as the hostname instead. Submit the form, open the integration's entity list, and note the assigned `camera.*` ID.

**Add the card.** Open the dashboard you want to edit, select the pencil, then **Add card** (in a Sections dashboard, select **+** inside the section). Choose **Picture entity**, select your camera, set **Camera view** to **Live**, then select **Save → Done**. Alternatively, choose **Manual** and paste the following, replacing `entity` with the ID from the previous step.

```yaml
type: picture-entity
entity: camera.xiaomi_1c_camera
camera_view: live
show_state: false
```

Reopen the dashboard and look for a changing grayscale picture. If the Web UI shows live video but the card shows a still, check the entity ID and `camera_view: live`. If the integration cannot connect, check the internal hostname, port, and camera credentials above. The card itself only needs the entity ID. [Home Assistant card documentation](https://www.home-assistant.io/dashboards/picture-entity/)

## What it does

- Copies the 640×480 grayscale Y plane after AVA's vendor `GetImageFrame` returns.
- Does not open `/dev/video0` a second time or reconfigure V4L2.
- Keeps only the latest frame in robot tmpfs and streams it on demand over SSH.
- Uses a five-second lease so docked test-pattern suppression expires after a lost viewer.
- Can reload the probe after a reboot only after two `docked` or `idle` observations.
- The HA Web UI and dashboard share one image source. After the last viewer leaves, the camera relay stops following a short grace period.

## Compatibility and limits

| Item | Validated value |
|---|---|
| Robot | Xiaomi 1C / STYTJ01ZHM |
| Internal model | `dreame.vacuum.mc1808` |
| Platform | MR133, ARMv7 |
| Vendor firmware | `4.3.3_1122` |
| Sensor/output | OV7251, 640×480 grayscale |
| Short docked test | approximately 9.97 fps |

## Privacy and safety

The camera can reveal the interior of a home. The app is local-only, captures only while viewed, and does not record video by default. Its SSH key grants root access to the robot and is included in app backups; protect those backups accordingly.

Keep the internal MJPEG endpoint, SSH, and Valetudo on a trusted network. Read [SECURITY.md](SECURITY.md) and the app documentation before enabling automatic camera preparation.

## Development

The app itself supports `aarch64` and `amd64` Home Assistant hosts. During the container build, Zig cross-compiles the included helper source for the robot's separate ARMv7/glibc 2.23 environment. No opaque robot binaries are committed.

Run the offline test suite from the repository root:

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile xiaomi_1c_camera/app/*.py xiaomi_1c_camera/robot/session.py
sh -n xiaomi_1c_camera/robot/supervisor.sh
```

Tests use synthetic frames and fake robot APIs. They do not connect to a robot or Home Assistant.

See [reverse-engineering notes](docs/REVERSE_ENGINEERING.md), [validation status](docs/VALIDATION.md), and [contribution guidelines](CONTRIBUTING.md) for the current evidence and reproduction requirements.

## License

Original source in this repository is MIT licensed. Vendor firmware, binaries, configuration dumps, calibration images, audio files, credentials, and private test imagery are deliberately excluded.
