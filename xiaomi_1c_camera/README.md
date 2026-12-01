# Xiaomi 1C Camera

On-demand local camera preview for a rooted Xiaomi 1C / `dreame.vacuum.mc1808` running the verified `4.3.3_1122` vendor firmware.

The app runs on `aarch64` and `amd64` Home Assistant hosts and cross-compiles its ARMv7 robot helpers from source during the container build. It does not contain vendor firmware, binaries, credentials, audio, calibration data, or private imagery.

Open the app Web UI after configuring and starting it. If no SSH key is present, the setup panel lets an HA administrator select and securely import an existing private-key file.

The Documentation tab explains camera preparation, the two internal MJPEG URLs and how to display the live camera on a dashboard. [Dashboard guide](https://github.com/hsiangenlinlin/xiaomi-1c-camera#add-the-live-camera-to-a-dashboard) · [繁體中文](https://github.com/hsiangenlinlin/xiaomi-1c-camera/blob/main/README.zh-TW.md#把即時畫面加到-dashboard)
