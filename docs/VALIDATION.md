# Validation status

## Confirmed on one device

- New 640×480 grayscale environment frame captured from AVA's existing camera buffer.
- One-fps streaming across docked, cleaning, paused, returning, and docked states.
- A short docked 10-fps run received 884 frames in approximately 89 seconds, with one observed sequence gap.
- Closing the viewer lets the five-second lease expire and restores the vendor-requested docked test pattern.
- User-reported normal operation of the current deployed implementation for several days.

## Camera-only release checks

- The offline tests use synthetic frames and a simulated robot to exercise streaming, authentication, key setup, viewer cleanup, preparation and calibration checks.
- Chromium displayed synthetic 640×480 frames and released the stream when the viewer closed.
