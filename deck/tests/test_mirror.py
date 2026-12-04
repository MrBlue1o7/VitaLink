"""Vita Link Mirror tests: protocol records, chunk geometry (which must match the Vita-side C
core byte for byte), the uinput mapping, the test-pattern source and the dry-run pipeline.

Runs headless and without hardware: python3 tests/test_mirror.py (from deck/).
"""
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))

import vitalink_mirror as mirror

ok = []


def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)


# ---------------------------------------------------------------- 1. record layout
record = mirror.build_record(mirror.TYPE_CHUNK, mirror.FLAG_FIRST, 0x1234, 3, 8, b"\x01\x02")
check("record magic and version", record[0:2] == b"VM" and record[2] == 1)
check("record header is 20 bytes", mirror.HEADER_SIZE == 20 and len(record) == 22, len(record))
check("type and flags", record[3] == mirror.TYPE_CHUNK and record[4] == mirror.FLAG_FIRST)
check("frame id little-endian", record[6:8] == b"\x34\x12", record[6:8])
check("chunk index and count", record[8:10] == b"\x03\x00" and record[10:12] == b"\x08\x00", record[8:12])
check("payload length", int.from_bytes(record[12:16], "little") == 2)
check("crc is optional and zero by default", int.from_bytes(record[16:20], "little") == 0)
check("payload follows the header", record[20:] == b"\x01\x02")
with_crc = mirror.build_record(mirror.TYPE_CHUNK, 0, 1, 0, 1, b"123456789", crc=True)
check("crc when asked for", int.from_bytes(with_crc[16:20], "little") == 0xCBF43926)

# ---------------------------------------------------------------- 2. chunk geometry matches the C core
total = 480 * 272 * 2
check("one 480x272 RGB565 frame", total == 261120)
check("chunk size", mirror.chunk_size(total, 8) == 32640)
check("chunk offsets", [mirror.chunk_offset(total, 8, i) for i in (0, 1, 7)] == [0, 32640, 228480])
check("index past the end", mirror.chunk_offset(total, 8, 8) == total)
check("uneven split", mirror.chunk_size(100, 8) == 13 and mirror.chunk_offset(100, 8, 7) == 91)
check("degenerate inputs", mirror.chunk_size(0, 8) == 0 and mirror.chunk_size(100, 0) == 0)

# ---------------------------------------------------------------- 3. the host's records reassemble exactly
def vitaside_assemble(records, total_bytes):
    """A port of vl_mirror_assembly_add, so the two implementations are checked against each other."""
    buf = bytearray(total_bytes)
    received, count, frame = 0, 0, None
    for record in records:
        magic, version, kind, flags, frame_id, index, count_in, length, _crc = mirror.HEADER.unpack_from(record)
        payload = record[mirror.HEADER_SIZE:]
        assert magic == b"VM" and version == 1 and kind == mirror.TYPE_CHUNK
        assert len(payload) == length
        if frame is None or frame_id != frame:
            frame, count, received = frame_id, count_in, 0
            buf = bytearray(total_bytes)
        size = mirror.chunk_size(total_bytes, count)
        offset = index * size
        assert offset < total_bytes and len(payload) <= total_bytes - offset
        assert len(payload) <= size, "payload spills into the next chunk"
        buf[offset:offset + len(payload)] = payload
        received += 1
    return bytes(buf), received == count


frame = bytes((i * 7) & 0xFF for i in range(total))
records = mirror.frame_records(frame, 9, 8)
check("eight records per frame", len(records) == 8, len(records))
check("every record carries the frame id", all(mirror.HEADER.unpack_from(r)[4] == 9 for r in records))
rebuilt, complete = vitaside_assemble(records, total)
check("frame reassembles byte for byte", complete and rebuilt == frame)
shuffled = [records[i] for i in (3, 0, 7, 1, 2, 5, 4, 6)]
rebuilt, complete = vitaside_assemble(shuffled, total)
check("out-of-order still reassembles", complete and rebuilt == frame)
small = mirror.frame_records(b"\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09", 1, 3)
check("last chunk is short", [len(r) - mirror.HEADER_SIZE for r in small] == [4, 4, 2])
check("chunk count is clamped", len(mirror.frame_records(frame, 2, 0)) == 1
      and len(mirror.frame_records(frame, 2, 1000)) == mirror.MAX_CHUNKS)

# ---------------------------------------------------------------- 4. the Vita's reply
alive = struct.pack("<2sBBII4BHH", b"VI", 1, 1, 0x4400, 10, 250, 128, 128, 77, 0)
parsed = mirror.parse_input(alive)
check("input reply parses", parsed and parsed["alive"] and parsed["buttons"] == 0x4400, parsed)
check("sticks and frame id", parsed["left"] == (10, 250) and parsed["right"] == (128, 128)
      and parsed["frame"] == 77)
check("dead link is visible", mirror.parse_input(alive[:3] + b"\x00" + alive[4:])["alive"] is False)
for bad in (b"", b"VI", None, b"XX\x01\x01" + b"\x00" * 12):
    check("invalid reply rejected: %r" % (bad,), mirror.parse_input(bad) is None)
check("wrong version rejected", mirror.parse_input(b"VI\x02\x01" + b"\x00" * 12) is None)

# ---------------------------------------------------------------- 5. controller translation
values = mirror.pad_values({"buttons": 0x4000 | 0x10, "left": (255, 0), "right": (128, 128)})
check("cross is south", values[(mirror.EV_KEY, mirror.BTN_SOUTH)] == 1)
check("d-pad up is hat -1", values[(mirror.EV_ABS, mirror.ABS_HAT0Y)] == -1)
check("unused buttons are zero", values[(mirror.EV_KEY, mirror.BTN_EAST)] == 0)
check("stick extremes", values[(mirror.EV_ABS, mirror.ABS_X)] == 32767
      and values[(mirror.EV_ABS, mirror.ABS_Y)] == -32768, values)
check("centred stick", values[(mirror.EV_ABS, mirror.ABS_RX)] == 0)
check("stick_axis clamps", mirror.stick_axis(0) == -32768 and mirror.stick_axis(128) == 0
      and mirror.stick_axis(255) == 32767 and mirror.stick_axis(-50) == -32768
      and mirror.stick_axis(400) == 32767)
check("uinput setup ABI", __import__("ctypes").sizeof(mirror.VirtualPad._Setup) == 92)
triggers = mirror.pad_values({"buttons": 0x100 | 0x200})
check("L2/R2 become analog triggers", triggers[(mirror.EV_ABS, mirror.ABS_Z)] == 255
      and triggers[(mirror.EV_ABS, mirror.ABS_RZ)] == 255)
dpad_right = mirror.pad_values({"buttons": 0x20})
check("d-pad right is hat +1", dpad_right[(mirror.EV_ABS, mirror.ABS_HAT0X)] == 1)
events, state = mirror.pad_events({"buttons": 0x4000})
check("first frame reports changes and one SYN", events[-1] == (mirror.EV_SYN, mirror.SYN_REPORT, 0)
      and (mirror.EV_KEY, mirror.BTN_SOUTH, 1) in events, events)
more, state2 = mirror.pad_events({"buttons": 0x4000}, state)
check("no change means no events", more == [], more)
released, _ = mirror.pad_events({"buttons": 0}, state2)
check("release is reported", (mirror.EV_KEY, mirror.BTN_SOUTH, 0) in released, released)
for bit, code in mirror.BUTTON_KEYS.items():
    check("button 0x%05x maps to a key" % bit, isinstance(code, int) and code > 0)

# ---------------------------------------------------------------- 6. the test-pattern source
pattern = mirror.TestPattern(64, 36, 30)
first = pattern.read()
second = pattern.read()
check("pattern frame size", len(first) == 64 * 36 * 2)
check("pattern frames differ", first != second)
check("pattern is RGB565", len(first) % 2 == 0)

# ---------------------------------------------------------------- 7. dry run, end to end
link = mirror.NullLink(chunks=4)
link.open()
for i in range(3):
    link.send_frame(first, i)
stats = mirror.Stats()
stats.frame(time.monotonic(), len(first))
stats.update(link, {"alive": True, "frame": 2, "buttons": 0, "left": (128, 128), "right": (128, 128)}, 3)
check("dry run counts frames and bytes", link.sent_frames == 3 and link.sent_bytes == 3 * (len(first) + 4 * mirror.HEADER_SIZE))
check("dry run reports no errors", link.errors == 0)
check("stats see a frame", stats.fps >= 0 and stats.mbps >= 0)

# ---------------------------------------------------------------- 8. status rows the UI draws
rows = mirror.statuses({"ok": True, "detail": "found"}, {"ok": False, "detail": "old plugin", "hint": "update"},
                       {"ok": True, "detail": "test pattern"}, {"ok": None, "detail": "starting"})
check("four status rows", [r["label"] for r in rows] == ["VITA", "PLUGIN", "CAPTURE", "CONTROLS"], rows)
check("ok/False/None are preserved", [r["ok"] for r in rows] == [True, False, True, None], rows)
check("hints reach the row", rows[1]["hint"] == "update")

print("mirror: %d checks passed" % len(ok))
