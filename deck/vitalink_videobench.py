#!/usr/bin/env python3
# Vita Link video bench (v0.4.2+): measures what the Vita's USB video really delivers, per mode.
# Read-only: opens the vitastream camera, counts frames for a few seconds, closes it. Sends no controls.
# Close the Vita Link app first (only one program can read the camera at a time).
#   python3 vitalink_videobench.py                 # all 60/30 fps modes, 6 s each
#   python3 vitalink_videobench.py --modes 960x544@60,864x488@60 --seconds 10
# Per mode it prints: frames/s, distinct (changed) frames/s, frame gap avg / p95 / max, and how many
# gaps were later than 1.5 frames. "Distinct" shows the game's own frame rate as seen through USB.
import argparse, ctypes, errno, os, sys, time, zlib
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vitalink_app as app

def run_mode(dev, w, h, fps, seconds):
    try:
        cap = app.VitaCapture(dev, w=w, h=h, fps=fps)
    except OSError as e:
        if e.errno == errno.EBUSY:
            sys.exit("camera busy - close the Vita Link app first, then run this again")
        return {"mode": "%dx%d@%d" % (w, h, fps), "error": str(e)}
    except RuntimeError as e:
        return {"mode": "%dx%d@%d" % (w, h, fps), "error": str(e)}
    stamps, distinct, last_crc = [], 0, None
    rows = [int(h * (i + 0.5) / 24) for i in range(24)]
    t_end = time.monotonic() + 1.0 + seconds   # first second = warm-up, not counted
    t_count = time.monotonic() + 1.0
    try:
        while time.monotonic() < t_end:
            time.sleep(0.001)
            got = cap.latest()
            for t in cap.stamps:
                if time.monotonic() >= t_count: stamps.append(t)
            del cap.stamps[:]
            if got:
                idx, ts = got
                if time.monotonic() >= t_count:
                    base = cap.ptr(idx); crc = 0
                    for r in rows:
                        crc = zlib.crc32(ctypes.string_at(base + r * cap.pitch, w), crc)
                    if crc != last_crc: distinct += 1
                    last_crc = crc
                cap.requeue(idx)
    finally:
        cap.close()
    gaps = sorted((b - a) * 1000 for a, b in zip(stamps, stamps[1:]))
    if not gaps:
        return {"mode": "%dx%d@%d" % (w, h, fps), "error": "no frames"}
    span = stamps[-1] - stamps[0]
    return {"mode": "%dx%d@%d" % (w, h, fps), "fps": (len(stamps) - 1) / span if span else 0,
            "distinct_fps": distinct / seconds, "gap_avg": sum(gaps) / len(gaps),
            "gap_p95": gaps[int(len(gaps) * 0.95)], "gap_max": gaps[-1],
            "late": sum(1 for g in gaps if g > 1.5 * 1000.0 / fps), "n": len(gaps),
            "mb_s": (len(stamps) - 1) / span * w * h * 1.5 / 1e6 if span else 0}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device")
    ap.add_argument("--seconds", type=float, default=6)
    ap.add_argument("--modes", default="960x544@60,896x504@60,864x488@60,960x544@30")
    a = ap.parse_args()
    dev = a.device or app.find_vita_device()
    if not dev: sys.exit("no Vita camera found - is the Vita plugged in by USB?")
    print("device %s" % dev, flush=True)
    for m in a.modes.split(","):
        size, fps = m.split("@"); w, h = (int(v) for v in size.lower().split("x"))
        r = run_mode(dev, w, h, int(fps), a.seconds)
        if "error" in r: print("%-12s ERROR %s" % (r["mode"], r["error"]), flush=True); continue
        print("%-12s %5.1f fps (%4.1f MB/s)  distinct %5.1f/s  gap avg %5.1f p95 %5.1f max %5.1f ms  late %d/%d"
              % (r["mode"], r["fps"], r["mb_s"], r["distinct_fps"], r["gap_avg"], r["gap_p95"], r["gap_max"], r["late"], r["n"]), flush=True)
        time.sleep(0.5)

if __name__ == "__main__":
    main()
