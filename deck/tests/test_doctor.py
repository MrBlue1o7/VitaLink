"""Doctor tests: report shape, redaction, probe isolation, and that every actionable
check carries a repair step. No hardware is needed: absence of a Vita, V4L2 node,
pactl or libusb is exactly what the probes must handle.

Runs headless: python3 tests/test_doctor.py (from deck/).
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DECK = os.path.dirname(HERE)
sys.path.insert(0, DECK)
sys.path.insert(0, os.path.join(DECK, "vendor"))

import vitalink_doctor as doc

ok = []


def check(name, cond, info=""):
    assert cond, "%s FAILED %s" % (name, info)
    ok.append(name)


# ---------------------------------------------------------------- 1. redaction
red = doc.redact("Vita at 192.168.1.100:1338, config /home/deck/VitaLink, mac /Users/someone/Apps")
check("IPv4 removed", "192.168.1.100" not in red and "x.x.x.x" in red, red)
check("linux home removed", "/home/deck" not in red and "~" in red, red)
check("mac home removed", "/Users/someone" not in red, red)
check("version numbers survive", doc.redact("SDL 2.32.10, python 3.11.2") == "SDL 2.32.10, python 3.11.2")
check("explicit path removed", "deck" not in doc.redact("in /opt/x", ["/opt/x"]))
check("redaction is idempotent", doc.redact(red) == red)

# ---------------------------------------------------------------- 2. a check says what to do
good = doc.Check("k", "label", doc.OK, "fine")
bad = doc.Check("k", "label", doc.FAIL, "broken", "do this")
check("text format", good.text() == "OK label: fine" and bad.text() == "FAIL label: broken")

# ---------------------------------------------------------------- 3. probing is isolated
def boom(context):
    raise RuntimeError("probe exploded")


checks = doc.run_all({"version": "test"}, probes={"video": boom})
check("a raising probe becomes one failed check",
      any(c.status == doc.FAIL and "probe exploded" in c.detail for c in checks), checks)
check("the other probes still run", len(checks) > 3)

called = []


def fake(name, status=doc.OK, repair=""):
    def probe(context):
        called.append(name)
        return [doc.Check(name, name, status, "detail of " + name, repair)]
    return probe


checks = doc.run_all({}, probes={k: fake(k) for k in ("usb", "video", "audio")},
                     only=("usb", "video", "audio"))
check("only the chosen probes run", sorted(called) == ["audio", "usb", "video"], called)
check("order follows PROBE_ORDER",
      [c.key for c in checks] == [k for k in doc.PROBE_ORDER if k in ("usb", "video", "audio")], checks)

# ---------------------------------------------------------------- 4. summary and verdict
mixed = [doc.Check("a", "a", doc.OK, ""), doc.Check("b", "b", doc.WARN, "", "fix it"),
         doc.Check("c", "c", doc.FAIL, "", "fix it"), doc.Check("d", "d", doc.SKIP, "")]
check("summary counts", doc.summary(mixed) == {doc.OK: 1, doc.WARN: 1, doc.FAIL: 1, doc.SKIP: 1}, doc.summary(mixed))
check("verdict is the worst", doc.verdict(mixed) == doc.FAIL)
check("warnings are a warn verdict", doc.verdict(mixed[:2]) == doc.WARN)
check("all ok is ok", doc.verdict([doc.Check("a", "a", doc.OK, "")]) == doc.OK)
check("nothing at all", doc.verdict([]) == doc.SKIP)

# ---------------------------------------------------------------- 5. the report
report = doc.format_report(mixed, {"version": "0.5.0-test"})
check("report names the verdict", "something is broken" in report, report)
check("report has the version", "0.5.0-test" in report)
check("report lists repairs", "fix: fix it" in report)
check("report keeps the counts", "1 ok, 1 warning(s), 1 failed, 1 skipped" in report, report)
check("report is redacted", "192.168" not in doc.format_report(
    [doc.Check("a", "a", doc.OK, "Vita at 192.168.1.100")], {}))

# ---------------------------------------------------------------- 6. the in-app lines
lines = doc.report_lines(mixed)
check("most serious first", lines[0][1] == doc.FAIL and lines[0][0].startswith("FAIL"), lines)
check("a failure carries its fix", any(t.startswith("> fix it") for t, _ in lines), lines)
check("skipped checks are hidden when there is news",
      not any(s == doc.SKIP and "d:" in t for t, s in lines), lines)
many = [doc.Check("k%d" % i, "l%d" % i, doc.WARN, "d" * 80) for i in range(30)]
long_lines = doc.report_lines(many)
check("line count is capped", len(long_lines) <= 17, len(long_lines))
check("long lines are shortened", all(len(t) <= 64 for t, _ in long_lines), [t for t, _ in long_lines][:2])
check("empty list still says something", doc.report_lines([])[0][0] == "EVERYTHING CHECKED OUT OK")

# ---------------------------------------------------------------- 7. a real run on this machine
checks = doc.run_all({"version": "real", "controls": None, "streaming": False, "audio_enabled": True})
keys = [c.key for c in checks]
check("a real run reports python, libusb, pyusb and the video path",
      {"python", "libusb", "pyusb"} <= set(keys) and any(k.startswith("video") for k in keys), keys)
for c in checks:
    check("status is known: %s" % c.key, c.status in (doc.OK, doc.WARN, doc.FAIL, doc.SKIP), c.status)
    check("detail is filled: %s" % c.key, isinstance(c.detail, str) and c.detail != "", c)
    if c.status in (doc.FAIL, doc.WARN):
        check("actionable check has a repair: %s" % c.key, bool(c.repair), c)
check("no hardware means a failed or skipped verdict, never a crash",
      doc.verdict(checks) in (doc.FAIL, doc.WARN, doc.SKIP), doc.verdict(checks))

# the controls probe needs a live object: with none it must say so, not fail
check("controls probe without the app is a skip",
      doc.probe_controls({})[0].status == doc.SKIP)
check("audio probe honours AUDIO=off",
      doc.probe_audio({"audio_enabled": False})[0].status == doc.SKIP)

# video node discovery must not raise on any machine
nodes = doc.video_nodes()
check("video_nodes returns tuples", all(len(n) == 3 for n in nodes), nodes)

print("doctor: %d checks passed" % len(ok))
