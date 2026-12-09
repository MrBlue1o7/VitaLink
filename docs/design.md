# Design notes: one cable for picture, sound and controls

These notes record how the vitastream-vitalink fork was designed. The packet
format itself is in [protocol.md](protocol.md).

## Starting point

Upstream vitastream 2.3 (commit `65621f2`, GPL-3.0) presents the Vita as one USB
device, `054c:1337`, with four interfaces:

- an interface association for UVC: interface 0 VideoControl and interface 1
  VideoStreaming (bulk IN, 512-byte packets at high speed);
- an interface association for UAC1: interface 2 AudioControl and interface 3
  AudioStreaming (isochronous IN on alt 1, 48 kHz, 16-bit stereo).

Before the fork, Vita Link sent controls over Wi-Fi to vitacompanion. That
worked, but Wi-Fi command round trips had a median of about 7 ms with spikes of
150-460 ms (measured during development; raw data not included), which is noticeable in
action games.

## Addition

A fifth interface, vendor class `0xFF`, with a single 64-byte interrupt OUT
endpoint. The host sends a full state packet on every change, plus a keepalive.

On the Vita, each OUT completion copies the packet and a worker thread applies
the difference through vitacompanion's exported kernel API
(`VitaCompanionKernel`: set buttons, set analog, set touch). The functions are
looked up at run time, so the plugin does not link against vitacompanion, and
there is only ever one owner of the emulated controller. If no packet arrives for 250 ms, or USB is
detached, all input is released.

## Host side

On Linux, `uvcvideo` binds interfaces 0-1 and `snd-usb-audio` binds 2-3, which
leaves interface 4 unclaimed. Vita Link claims it with libusb through a vendored
copy of pyusb, so nothing needs to be installed system-wide on SteamOS. The
deck user is expected to get access to the device through `uaccess` (unverified, see the README's
note on wired controls and udev); the udev rule in `deck/70-vitalink-vitastream.rules` is only
needed where that is not the case.

`CONTROLS=auto` uses USB when interface 4 is present and usable, and otherwise
falls back to Wi-Fi. The overlay shows which transport is active
(`USB OK` / `NET OK`).

## Risks considered

- A kernel plugin bug can crash the Vita. Recovery is always possible: hold
  **L** while booting to skip plugins, then edit `ur0:tai/config.txt`.
- Changing the configuration descriptor could break video and audio
  enumeration. The first fork build therefore only counted packets, and
  interfaces 0-3 are serialized byte-for-byte as in upstream. The descriptor
  grew from 388 to 404 bytes on the wire; the size limit of SceUdcd's internal
  buffer is not documented, but 404 bytes works on 3.60.
- Keeping the diff small (descriptors plus `vl_input*.c`) makes it easier to
  rebase onto new vitastream releases.

## Screen off (v0.4.4)

The first attempt (Vita Link 0.4.3) used vitacompanion's `screen off`
command. That goes through the power manager and brings up the lock screen.
Plugin build `bcdDevice 0x0101` instead accepts a backlight request in packet
byte 19 and switches only the panel backlight (SceOled/SceLcd), the same path
as vitastream's own `screen=off` setting. The plugin restores the backlight
when streaming stops, the cable is pulled or packets stop for one second.
