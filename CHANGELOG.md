# Changelog

## Vita Link (Steam Deck app)

### 0.4.4
- Vita screen off is now done by the plugin itself (packet byte 19, plugin `bcdDevice 0x0101`): backlight
  only, no lock screen, relit automatically when Vita Link quits or crashes or the cable is pulled.
- All libusb calls are serialized under one lock, fixing a crash on replug or exit.

### 0.4.3
- `VITA_SCREEN` setting and Select+D-pad Down toggle (first version, using vitacompanion's screen command,
  which raised the lock screen; replaced in 0.4.4).

### 0.4.2
- Select+B cycles video modes FULL (960x544 60), SMOOTH (864x488 60) and 30 FPS (960x544 30); the choice is
  remembered.

### 0.4.1
- `VIDEO_FPS` and `VIDEO_SIZE` settings to fit the Vita's USB bandwidth.
- Frame-rate and frame-gap statistics in the overlay; `vitalink_videobench.py`.

### 0.4
- Controls over the USB cable with the vitastream-vitalink plugin, with automatic Wi-Fi fallback
  (`CONTROLS=auto|usb|wifi`).
- Vendored pyusb 1.3.1; optional uaccess udev rule.

### 0.3
- Vita audio on the Deck through vitastream's USB audio, only while Vita Link is open.
- L1/R1 sent as the Vita's real shoulder buttons.

### 0.2
- Button profiles (`default`, `shooter`, `classic`) and per-button `MAP_*` overrides, including rear-touch
  corners and screen taps.
- Lighter Wi-Fi traffic: 30 Hz stick cap with adaptive back-off, `WIFI_SAVER`, ACK latency in the overlay.

### 0.1
- First release: Vita screen on the Deck over USB (V4L2 + SDL2), controls over Wi-Fi through vitacompanion,
  status overlay.

## vitastream-vitalink (plugin)

### v2.3-vl2
- Backlight on/off request in packet byte 19; `bcdDevice 0x0101`.
- Diagnostic builds can trace packet buttons and the SceCtrl kernel view.

### v2.3-vl1
- USB interface 4 (vendor, 64-byte interrupt OUT) for host input, injected through vitacompanion 1.11.
- 250 ms watchdog; OUT endpoint re-armed on every attach.
