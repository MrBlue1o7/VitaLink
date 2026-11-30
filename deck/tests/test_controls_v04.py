"""v0.4 Controls: auto-switch handshake, never both transports, release on switch/exit."""
import os, socket, sys, threading, time
sys.path.insert(0, os.getcwd())
import vitalink_app as app
import vitalink_usbinput as usbin

# fake vitacompanion: one command line per connection
cmds = []
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind(("127.0.0.1", 0)); srv.listen(16)
port = srv.getsockname()[1]
def serve():
    while True:
        c, _ = srv.accept(); data = b""
        c.settimeout(2)
        try:
            while not data.endswith(b"\n"):
                d = c.recv(4096)
                if not d: break
                data += d
        except OSError: pass
        if data: cmds.append((time.monotonic(), data.decode().strip()))
        try: c.sendall(b"ok\n")
        except OSError: pass
        c.close()
threading.Thread(target=serve, daemon=True).start()

usb_pkts = []
state = {"available": True, "fail_write": False}
class FakeEp:
    bEndpointAddress, wMaxPacketSize = 0x02, 64
    def write(self, data, timeout):
        if state["fail_write"]: raise OSError(19, "No such device")
        usb_pkts.append((time.monotonic(), bytes(data))); return 64
class FakeSender(usbin.UsbInputSender):
    def open(self):
        if not state["available"]: raise usbin.UsbUnavailable("no-device", "not found")
        self.dev, self.ep, self.intf = object(), FakeEp(), None
    def close_device(self): self.dev = self.ep = None
usbin.UsbInputSender = FakeSender

wifi = app.VitaLink("127.0.0.1", port); wifi.start()
c = app.Controls("auto", wifi)
def run(desired, secs):
    t_end = time.monotonic() + secs
    while time.monotonic() < t_end:
        c.tick(time.monotonic(), desired); time.sleep(1 / 60)

# 1) USB available at start: goes USB; Wi-Fi sends nothing
run({"btn:cross": True}, 0.6)
assert c.active == "usb", c.active
assert not cmds, cmds
pk = [p for _, p in usb_pkts]
assert pk and int.from_bytes(pk[-1][8:12], "little") == usbin.BUTTONS["cross"]
# keepalive while unchanged
n0 = len(usb_pkts); run({"btn:cross": True}, 0.5); assert len(usb_pkts) - n0 >= 4, len(usb_pkts) - n0
# 2) USB dies -> Wi-Fi resumes with release all first, then the state
state["fail_write"] = True; state["available"] = False
run({"btn:cross": True}, 1.0)
assert c.active == "wifi", c.active
assert cmds and cmds[0][1].startswith("release all") and "press cross" in " ".join(x for _, x in cmds), cmds
t_usb_last = usb_pkts[-1][0]
assert all(t > t_usb_last for t, _ in cmds), "overlap!"
# 3) USB comes back -> Wi-Fi releases (it held cross) and goes quiet before the first USB packet
state["fail_write"] = False; state["available"] = True
ncmd = len(cmds); n1 = len(usb_pkts)
run({"btn:cross": True}, 3.0)
assert c.active == "usb"
rel = [t for t, x in cmds[ncmd:] if x == "release all"]
assert rel, cmds[ncmd:]
first_usb = usb_pkts[n1][0]
assert all(t <= first_usb for t, _ in cmds[ncmd:]), "Wi-Fi sent after USB started"
# 4) exit on USB: NEUTRAL sent, no Wi-Fi traffic
ncmd = len(cmds)
c.stop(); wifi.stop(); time.sleep(0.2)
assert usb_pkts[-1][1][3] & usbin.FLAG_NEUTRAL
assert len(cmds) == ncmd, cmds[ncmd:]
# 5) wifi mode never touches USB; usb mode never touches Wi-Fi
usb_pkts.clear(); cmds.clear()
w2 = app.VitaLink("127.0.0.1", port); w2.start(); c2 = app.Controls("wifi", w2)
for _ in range(20): c2.tick(time.monotonic(), {"btn:circle": True}); time.sleep(0.02)
time.sleep(0.2); w2.update({}); time.sleep(0.2); w2.stop()
assert cmds and not usb_pkts
cmds.clear(); state["available"] = False
w3 = app.VitaLink("127.0.0.1", port); w3.start(); c3 = app.Controls("usb", w3)
for _ in range(30): c3.tick(time.monotonic(), {"btn:circle": True}); time.sleep(0.02)
c3.stop(); w3.stop(); time.sleep(0.2)
assert not cmds and c3.active == "none" and c3.usb_reason == "no-device", (cmds, c3.active, c3.usb_reason)
# desired -> state mapping
s = usbin.state_from_desired({"btn:l1": True, "btn:ps": True, "stick:left-stick": (0, 255), "stick:right-stick": (300, -5),
                              "touch:front-touch 2": (1919, 1087), "touch:rear-touch 3": (5000, 10), "btn:x": False})
assert s.buttons == 0x400 | 0x10000 and s.left == (0, 255) and s.right == (255, 0)
assert s.front == [None, None, (1919, 1087), None] and s.rear == [None, None, None, (1919, 10)]
pkt = usbin.build_packet(s, 0)
assert pkt[17] == 0b0100 and pkt[18] == 0b1000 and int.from_bytes(pkt[28:30], "little") == 1919
print("controls v0.4: USB first, keepalive, USB->Wi-Fi with release all, Wi-Fi->USB handshake (no overlap), exit NEUTRAL, wifi-only and usb-only isolation, mapping: all passed")
