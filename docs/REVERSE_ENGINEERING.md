# Reverse-engineering notes

This document describes the reusable result without distributing Xiaomi or Dreame firmware, binaries, credentials, or captured household imagery.

## Scope

The current implementation is specific to the Xiaomi 1C / STYTJ01ZHM (`dreame.vacuum.mc1808`), MR133 ARMv7 platform, and the validated `4.3.3_1122` firmware. Treat every structure offset and symbol as firmware-specific until independently verified.

## Camera path

The vendor navigation process `/usr/bin/ava` already owns the OV7251 camera. Opening or reconfiguring `/dev/video0` from a second process is therefore deliberately avoided.

The preload library interposes the vendor C++ method:

```text
sunxi_cam::SunxiCam::GetImageFrame(sunxi_cam::ImageFrame*)
```

After the original method succeeds, the hook performs strict checks on the observed camera state and frame metadata. It accepts only the expected 640×480 NV21 buffer layout and copies the 307,200-byte Y plane while the original process still owns the dequeued buffer. The output is a grayscale PGM frame; the chroma plane is not copied.

When the vendor requests its docked test pattern, a second interposition can substitute the live setting only while a relay-maintained lease is fresh. The lease expires within five seconds if the viewer or network disappears.

## Process and storage model

Loading the library requires a controlled restart of AVA with `LD_PRELOAD`. The supervisor checks the freshly observed PID and executable before termination, avoids duplicate AVA processes, and defers restoration until the robot reports a stationary state where possible.

Installed helpers live under `/data/xiaomi_1c_camera`. Frames, leases, locks, and status are written under `/tmp/xiaomi_1c_camera_runtime`; the latest frame replaces the previous one atomically so continuous viewing does not intentionally write image data to flash.

The Home Assistant app builds all ARM helpers from the included source. It checks the supported firmware files and compares the robot's calibration with its own private pre-installation archive during installation and preparation.

## Known limitations

- Validation currently covers one physical robot and one firmware build.
- ABI offsets, mangled symbols, AVA arguments, and expected hashes may differ on any other build.
- Loading or restoring the hook restarts navigation and can interrupt a task.
- The grayscale implementation does not provide the NV21 chroma data.
- The current deployed implementation has user-reported normal operation for several days. See [VALIDATION.md](VALIDATION.md).

Contributions that add a device or firmware variant should include redacted observations, exact validation boundaries, recovery behavior, and independently reproducible tests. Do not submit vendor binaries or secrets.
