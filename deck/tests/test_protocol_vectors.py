"""Protocol conformance for the Deck app side of the wire.

The vectors live in the plugin repository and are the same file the Vita-side
parser test compiles, so the two halves of the packet format cannot drift apart:

    vita-plugin/tests/protocol-vectors.json

Vectors are declarative (field values, not raw hex). This test lays them out with
its own builder and requires deck/vitalink_usbinput.py to produce exactly the same
bytes; tests/test_vl_protocol.c (plugin repo) feeds the same file to the Vita-side
parser. Parser-only vectors ('host': false) describe malformed packets a host must
not send, so they are skipped here and covered there.

Runs headless: python3 tests/test_protocol_vectors.py (from deck/).
Set VITALINK_PROTOCOL_REQUIRED=1 to fail instead of skipping when the submodule is
not checked out (CI does).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
ROOT = os.path.dirname(DECK)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))

import vitalink_usbinput as usbin

PACKET = 64


def find_vectors():
    candidates = [os.environ.get("VITALINK_PROTOCOL_VECTORS"),
                  os.path.join(ROOT, "vita-plugin", "tests", "protocol-vectors.json")]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def put16(buf, offset, value):
    buf[offset] = value & 0xFF
    buf[offset + 1] = (value >> 8) & 0xFF


def put32(buf, offset, value):
    for i in range(4):
        buf[offset + i] = (value >> (8 * i)) & 0xFF


def layout(vector):
    """The documented layout, written independently of the app's encoder."""
    buf = bytearray(PACKET)
    buf[0:2] = vector.get("magic", "VL").encode("ascii")
    buf[2] = vector.get("version", 1) & 0xFF
    buf[3] = vector.get("flags", 0) & 0xFF
    put16(buf, 4, vector.get("seq", 0))
    put16(buf, 6, vector.get("length_field", PACKET))
    put32(buf, 8, vector.get("buttons", 0) & 0xFFFFFFFF)
    sticks = vector.get("sticks") or {}
    raw = vector.get("stick_raw")
    active = 0
    for port, name in enumerate(("left", "right")):
        point = sticks.get(name)
        if point:
            active |= 1 << port
            x, y = point
        elif raw:
            x, y = raw[2 * port], raw[2 * port + 1]
        else:
            x, y = 128, 128
        buf[12 + 2 * port], buf[13 + 2 * port] = x & 0xFF, y & 0xFF
    buf[16] = active
    buf[17] = vector.get("front_active", 0) & 0xFF
    buf[18] = vector.get("rear_active", 0) & 0xFF
    buf[19] = vector.get("display", 0) & 0xFF
    for base, key, mask_offset in ((20, "front", 17), (36, "rear", 18)):
        points = vector.get(key) or []
        mask = buf[mask_offset]
        for slot in range(4):
            if not (mask >> slot) & 1:
                continue
            x, y = points[slot] if slot < len(points) else (0, 0)
            put16(buf, base + slot * 4, x)
            put16(buf, base + slot * 4 + 2, y)
    put32(buf, 52, vector.get("host_time_ms", 0))
    reserved = vector.get("reserved") or [0] * 8
    buf[56:64] = bytes(reserved)[:8].ljust(8, b"\0")
    return bytes(buf)


def slots(vector, key, mask_key):
    points = vector.get(key) or []
    mask = vector.get(mask_key, 0)
    out = []
    for slot in range(4):
        if (mask >> slot) & 1:
            out.append(tuple(points[slot]) if slot < len(points) else (0, 0))
        else:
            out.append(None)
    return out


def state_for(vector):
    state = usbin.State()
    state.buttons = vector.get("buttons", 0)
    sticks = vector.get("sticks") or {}
    if sticks.get("left"):
        state.left = tuple(sticks["left"])
    if sticks.get("right"):
        state.right = tuple(sticks["right"])
    state.front = slots(vector, "front", "front_active")
    state.rear = slots(vector, "rear", "rear_active")
    return state


def main():
    path = find_vectors()
    if path is None:
        message = ("protocol vectors not found: check out the submodule "
                   "(git submodule update --init) or set VITALINK_PROTOCOL_VECTORS")
        if os.environ.get("VITALINK_PROTOCOL_REQUIRED") == "1":
            print("FAIL " + message)
            return 1
        print("skipped: " + message)
        return 0

    with open(path) as f:
        data = json.load(f)
    if data.get("packet_size") != PACKET or data.get("version") != 1:
        print("FAIL %s describes a protocol this app does not implement" % path)
        return 1

    checked = parser_only = 0
    failures = []

    def check(name, condition, detail=""):
        if not condition:
            failures.append("%s %s" % (name, detail))

    for vector in data["vectors"]:
        name = vector["name"]
        expected = layout(vector)
        check(name, len(expected) == PACKET, "vector builder produced %d bytes" % len(expected))
        if not vector.get("host", True):
            # malformed on purpose (bad magic, wrong length field...): the Vita side covers these
            parser_only += 1
            continue
        check(name, expected[0:2] == b"VL" and expected[6:8] == bytes([PACKET, 0]),
              "vector is not a well-formed v1 packet")
        state = state_for(vector)
        packet = usbin.build_packet(state, vector.get("seq", 0), vector.get("flags", 0),
                                    vector.get("host_time_ms", 0), vector.get("display", 0))
        check(name, isinstance(packet, (bytes, bytearray)))
        check(name, len(packet) == PACKET, "encoder wrote %d bytes" % len(packet))
        if bytes(packet) != expected:
            diff = ["%d: got %02x want %02x" % (i, packet[i], expected[i])
                    for i in range(PACKET) if packet[i] != expected[i]]
            check(name, False, "encoder disagrees with the spec: " + ", ".join(diff[:6]))
        check(name, bytes(packet[56:64]) == bytes(8), "reserved bytes are not zero")
        checked += 1

    # The app's own constants must agree with what the vectors describe.
    check("button mask", max(v.get("buttons", 0) for v in data["vectors"]) >= 0x1FFFF)
    check("touch range", usbin.TOUCH_MAX_X == 1919 and usbin.TOUCH_MAX_Y == 1087,
          "%r/%r" % (usbin.TOUCH_MAX_X, usbin.TOUCH_MAX_Y))
    check("display constants", (usbin.DISPLAY_DEFAULT, usbin.DISPLAY_ON, usbin.DISPLAY_OFF) == (0, 1, 2))

    if failures:
        for failure in failures:
            print("FAIL " + failure)
        return 1
    print("protocol: %d encoded vectors match the spec, %d parser-only vectors skipped (covered on the Vita side)"
          % (checked, parser_only))
    return 0


if __name__ == "__main__":
    sys.exit(main())
