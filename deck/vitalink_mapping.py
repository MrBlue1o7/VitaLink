#!/usr/bin/env python3
"""Vita Link mapping model (v0.5): which Deck control drives which Vita input.

Pure Python, no SDL, so it can be tested anywhere. The visual mapper edits a
Profile; the app turns it back into the same {deck control: "token+token"} spec
that the v0.2-v0.4 PROFILE/MAP_* settings produce, so the input path is unchanged.

The model is Vita-first: bindings are keyed by the Vita input (what the picture
shows) and list the Deck sources that drive it.
MIT licensed, like the rest of the Vita Link app.
"""
import copy, json, os, re

SCHEMA, SCHEMA_VERSION = "vitalink.mapping", 1
TOUCH_W, TOUCH_H = 1920, 1088

# ---------------------------------------------------------------- Vita inputs
# kind: button | stick | rear | front | motion. token = the v0.2 MAP_* target word.
# required: highlighted when nothing drives it. locked: shown, not editable.
def _vi(id, label, kind, token=None, required=True, locked=None, view="front"):
    return {"id": id, "label": label, "kind": kind, "token": token or id, "required": required,
            "locked": locked, "view": view}

FRONT_GRID = {}   # id -> (x, y): a 3x3 grid of tap points at the centres of the screen's sixths
for _r, (_rn, _y) in enumerate((("t", TOUCH_H // 6), ("m", TOUCH_H // 2), ("b", TOUCH_H * 5 // 6))):
    for _c, (_cn, _x) in enumerate((("l", TOUCH_W // 6), ("c", TOUCH_W // 2), ("r", TOUCH_W * 5 // 6))):
        FRONT_GRID["front_" + _rn + _cn] = (_x, _y)
_GRID_NAMES = {"tl": "TOP LEFT", "tc": "TOP", "tr": "TOP RIGHT", "ml": "LEFT", "mc": "CENTRE", "mr": "RIGHT",
               "bl": "BOTTOM LEFT", "bc": "BOTTOM", "br": "BOTTOM RIGHT"}

VITA_INPUTS = [
    _vi("cross", "Cross", "button"), _vi("circle", "Circle", "button"),
    _vi("square", "Square", "button"), _vi("triangle", "Triangle", "button"),
    _vi("up", "D-pad Up", "button"), _vi("down", "D-pad Down", "button"),
    _vi("left", "D-pad Left", "button"), _vi("right", "D-pad Right", "button"),
    _vi("l1", "L", "button"), _vi("r1", "R", "button"),
    _vi("start", "Start", "button"),
    _vi("select", "Select", "button", locked="Deck View (tap). Hold View for Vita Link hotkeys."),
    _vi("ps", "PS button", "button", required=False),
    _vi("left_stick", "Left stick", "stick", token="left-stick"),
    _vi("right_stick", "Right stick", "stick", token="right-stick"),
    _vi("rear_ul", "Rear touch upper left", "rear", "rear-ul", view="rear"),
    _vi("rear_ur", "Rear touch upper right", "rear", "rear-ur", view="rear"),
    _vi("rear_ll", "Rear touch lower left", "rear", "rear-ll", view="rear"),
    _vi("rear_lr", "Rear touch lower right", "rear", "rear-lr", view="rear"),
] + [_vi(k, "Screen tap " + _GRID_NAMES[k[6:]].lower(), "front", "front:%d,%d" % xy, required=False)
     for k, xy in FRONT_GRID.items()] + [
    _vi("motion", "Motion (tilt/gyro)", "motion", token="", required=False, view="rear",
        locked="Not supported yet: the USB input packet has no motion field."),
]
# PS TV-only bits (0x100/0x200 etc.) the old MAP_* syntax accepts. Kept on load/save, not drawn.
EXTRA_BUTTONS = ("l", "r", "l2", "r2", "l3", "r3")
for _b in EXTRA_BUTTONS:
    VITA_INPUTS.append(_vi(_b, "PS TV " + _b.upper(), "button", required=False, view="hidden"))
VITA_BY_ID = {v["id"]: v for v in VITA_INPUTS}
_TOKEN_TO_ID = {v["token"]: v["id"] for v in VITA_INPUTS if v["token"]}

# ---------------------------------------------------------------- Deck sources
DECK_BUTTONS = ("A", "B", "X", "Y", "LB", "RB", "LT", "RT", "L3", "R3", "START",
                "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT", "PADDLE1", "PADDLE2", "PADDLE3", "PADDLE4")
DECK_STICKS = ("LEFT_STICK", "RIGHT_STICK")
RESERVED = {"BACK": "Deck View/Select is the Vita Link hotkey button (tap = Vita Select)"}
DECK_LABELS = {"A": "A", "B": "B", "X": "X", "Y": "Y", "LB": "L1", "RB": "R1", "LT": "L2", "RT": "R2",
               "L3": "L3", "R3": "R3", "START": "Menu", "DPAD_UP": "D-pad Up", "DPAD_DOWN": "D-pad Down",
               "DPAD_LEFT": "D-pad Left", "DPAD_RIGHT": "D-pad Right", "PADDLE1": "R4", "PADDLE2": "L4",
               "PADDLE3": "R5", "PADDLE4": "L5", "LEFT_STICK": "Left stick", "RIGHT_STICK": "Right stick"}
# Deck controls that the View(Select)+X hotkeys swallow while View is held (vitalink_app combo_names).
SELECT_COMBO_SHADOWED = ("X", "Y", "A", "B", "START", "DPAD_DOWN", "DPAD_UP", "DPAD_LEFT", "RB")
KEY_PREFIX = "KEY:"   # keyboard sources, e.g. "KEY:Space" (SDL key names)


def source_kind(src):
    if src in DECK_STICKS: return "stick"
    if src in DECK_BUTTONS or src.startswith(KEY_PREFIX): return "digital"
    return None


def deck_label(src):
    if src.startswith(KEY_PREFIX): return "Key " + src[len(KEY_PREFIX):]
    return DECK_LABELS.get(src, src)


def accepts(target_id, src):
    """Can this Deck source drive this Vita input?"""
    try: v = vita_input(target_id)
    except ValueError: v = None
    if v is None or v["locked"]: return False
    k = source_kind(src)
    return k == "stick" if v["kind"] == "stick" else k == "digital"


def vita_input(target_id):
    """Known input, or a custom screen tap 'front@X,Y' from an older MAP_* line."""
    v = VITA_BY_ID.get(target_id)
    if v is None and target_id.startswith("front@"):
        x, y = target_id[6:].split(",")
        v = _vi(target_id, "Screen tap at %s,%s" % (x, y), "front", "front:%s,%s" % (x, y), required=False)
    return v


def token_to_id(tok):
    tok = tok.lower()
    if tok in _TOKEN_TO_ID: return _TOKEN_TO_ID[tok]
    m = re.match(r"^front:(\d+),(\d+)$", tok)
    if m:
        x, y = min(TOUCH_W - 1, int(m.group(1))), min(TOUCH_H - 1, int(m.group(2)))
        for k, xy in FRONT_GRID.items():
            if xy == (x, y): return k
        return "front@%d,%d" % (x, y)
    raise ValueError("unknown Vita target %r" % tok)


# ---------------------------------------------------------------- profile
class MappingError(ValueError):
    pass


class Profile:
    """bindings: {vita input id: [deck sources]} (order kept). Everything else optional."""

    OPTION_CHOICES = {"touchscreen": ("front", "rear"), "mouse": ("touch", "right-stick")}

    def __init__(self, name="custom", bindings=None, based_on=None, titles=None, notes="", options=None):
        self.name, self.based_on, self.notes = name, based_on, notes
        self.options = {k: v for k, v in (options or {}).items() if v in self.OPTION_CHOICES.get(k, ())}
        self.bindings = {k: list(v) for k, v in (bindings or {}).items() if v}
        self.titles = list(titles or [])   # Vita title IDs for auto-switch (future; not used yet)

    # -- conversions
    @classmethod
    def from_spec(cls, spec, name="custom", based_on=None):
        """{deck control: 'cross+rear-ur'} (PROFILES + MAP_* merged, as vitalink_app builds it) -> Profile."""
        b, problems = {}, []
        for src, value in spec.items():
            for tok in value.replace("+", " ").split():
                if tok.lower() in ("none", "-", "off"): continue
                try: tid = token_to_id(tok)
                except ValueError as e: problems.append("%s: %s" % (src, e)); continue
                b.setdefault(tid, [])
                if src not in b[tid]: b[tid].append(src)
        b.setdefault("left_stick", ["LEFT_STICK"]); b.setdefault("right_stick", ["RIGHT_STICK"])
        p = cls(name, b, based_on)
        p.load_problems = problems
        return p

    def to_spec(self):
        """Back to {deck control: 'tok+tok'} for vitalink_app.parse_target. Sticks are not in the spec."""
        spec = {}
        for v in VITA_INPUTS + [vita_input(k) for k in self.bindings if k not in VITA_BY_ID]:
            if v["kind"] in ("stick", "motion"): continue
            for src in self.bindings.get(v["id"], ()):
                if src.startswith(KEY_PREFIX): continue
                spec[src] = (spec[src] + "+" if src in spec else "") + v["token"]
        for src in DECK_BUTTONS:
            spec.setdefault(src, "none")
        return spec

    def stick_sources(self):
        """{'left-stick': 'LEFT_STICK' | 'RIGHT_STICK' | None, 'right-stick': ...} (Vita stick <- Deck stick)."""
        out = {}
        for tid, key in (("left_stick", "left-stick"), ("right_stick", "right-stick")):
            s = [x for x in self.bindings.get(tid, ()) if x in DECK_STICKS]
            out[key] = s[0] if s else None
        return out

    def key_bindings(self):
        """{SDL key name: [legacy tokens]} for keyboard sources."""
        out = {}
        for tid, srcs in self.bindings.items():
            v = vita_input(tid)
            if v is None or v["kind"] in ("stick", "motion"): continue
            for s in srcs:
                if s.startswith(KEY_PREFIX): out.setdefault(s[len(KEY_PREFIX):], []).append(v["token"])
        return out

    def to_json(self):
        return {"schema": SCHEMA, "version": SCHEMA_VERSION, "name": self.name, "based_on": self.based_on,
                "titles": self.titles, "notes": self.notes, "options": dict(sorted(self.options.items())),
                "bindings": {k: self.bindings[k] for k in sorted(self.bindings, key=_order) if self.bindings[k]}}

    @classmethod
    def from_json(cls, d):
        if not isinstance(d, dict) or d.get("schema") != SCHEMA:
            raise MappingError("not a Vita Link mapping file")
        ver = d.get("version")
        if not isinstance(ver, int) or ver < 1:
            raise MappingError("bad mapping version %r" % (ver,))
        if ver > SCHEMA_VERSION:
            raise MappingError("mapping version %d is newer than this Vita Link (%d)" % (ver, SCHEMA_VERSION))
        problems, b = [], {}
        for tid, srcs in (d.get("bindings") or {}).items():
            try: v = vita_input(tid)
            except ValueError: v = None
            if v is None: problems.append("unknown Vita input %r" % tid); continue
            good = []
            for s in srcs if isinstance(srcs, list) else [srcs]:
                if not isinstance(s, str) or source_kind(s) is None: problems.append("%s: unknown Deck control %r" % (tid, s))
                elif v["locked"]: problems.append("%s is fixed and can't be remapped" % tid)
                elif not accepts(tid, s): problems.append("%s can't be driven by %s" % (tid, s))
                elif s not in good: good.append(s)
            if good: b[tid] = good
        opts = d.get("options") if isinstance(d.get("options"), dict) else {}
        for k, v in opts.items():
            if v not in cls.OPTION_CHOICES.get(k, ()): problems.append("option %s=%r ignored" % (k, v))
        p = cls(str(d.get("name") or "custom"), b, d.get("based_on"), d.get("titles"), d.get("notes") or "", opts)
        p.load_problems = problems
        return p

    def copy(self):
        return copy.deepcopy(self)

    # -- queries
    def sources_for(self, tid):
        return list(self.bindings.get(tid, ()))

    def targets_for(self, src):
        return [t for t in sorted(self.bindings, key=_order) if src in self.bindings[t]]

    def unmapped(self):
        return [v["id"] for v in VITA_INPUTS if v["required"] and not v["locked"] and not self.bindings.get(v["id"])]

    def issues(self):
        """Human-readable warnings for the mapper panel (never blocks saving)."""
        out = []
        for src in DECK_BUTTONS + DECK_STICKS:
            t = self.targets_for(src)
            if len(t) > 1:
                out.append("%s drives %d Vita inputs (%s)" % (deck_label(src), len(t), ", ".join(vita_input(x)["label"] for x in t)))
        # two rear zones can't both be held if they share a touch slot (fixed in 0.5: all four zones own a slot)
        return out


def _order(tid):
    ids = [v["id"] for v in VITA_INPUTS]
    return (ids.index(tid) if tid in ids else len(ids), tid)


# ---------------------------------------------------------------- editor (undo/redo)
class Editor:
    """Edits a Profile with undo/redo. bind() is press-to-bind: the pressed Deck control now drives
    this Vita input, and only this one (it is moved off any other input), replacing what drove it."""

    LIMIT = 100

    def __init__(self, profile):
        self.profile, self.saved = profile.copy(), profile.copy()
        self.undo_stack, self.redo_stack = [], []

    @property
    def dirty(self):
        return self.profile.to_json() != self.saved.to_json()

    def _push(self):
        self.undo_stack.append(self.profile.copy()); del self.undo_stack[:-self.LIMIT]
        self.redo_stack.clear()

    def bind(self, tid, src):
        """Returns {'moved_from': [ids], 'replaced': [srcs]} or raises MappingError."""
        if not accepts(tid, src):
            v = vita_input(tid)
            raise MappingError((v["locked"] if v and v["locked"] else "%s can't drive %s" % (deck_label(src), v["label"] if v else tid)))
        b = self.profile.bindings
        if b.get(tid) == [src]: return {"moved_from": [], "replaced": []}
        self._push()
        moved = [t for t in list(b) if t != tid and src in b[t]]
        for t in moved:
            b[t] = [s for s in b[t] if s != src]
            if not b[t]: del b[t]
        replaced = [s for s in b.get(tid, []) if s != src]
        b[tid] = [src]
        return {"moved_from": moved, "replaced": replaced}

    def clear(self, tid):
        if not self.profile.bindings.get(tid): return False
        self._push(); del self.profile.bindings[tid]; return True

    def swap(self, a, b):
        """Swap what drives two Vita inputs (e.g. both sticks, or Cross/Circle)."""
        pa, pb = self.profile.sources_for(a), self.profile.sources_for(b)
        if not all(accepts(b, s) for s in pa) or not all(accepts(a, s) for s in pb):
            raise MappingError("those two can't be swapped")
        self._push()
        for t, srcs in ((a, pb), (b, pa)):
            if srcs: self.profile.bindings[t] = list(srcs)
            else: self.profile.bindings.pop(t, None)

    def set_option(self, key, value):
        if value not in Profile.OPTION_CHOICES.get(key, ()): raise MappingError("bad option %s=%r" % (key, value))
        if self.profile.options.get(key) == value: return False
        self._push(); self.profile.options[key] = value; return True

    def reset_to(self, profile):
        self._push(); self.profile = profile.copy()

    def undo(self):
        if not self.undo_stack: return False
        self.redo_stack.append(self.profile.copy()); self.profile = self.undo_stack.pop(); return True

    def redo(self):
        if not self.redo_stack: return False
        self.undo_stack.append(self.profile.copy()); self.profile = self.redo_stack.pop(); return True

    def mark_saved(self):
        self.saved = self.profile.copy()


# ---------------------------------------------------------------- files
MAPPINGS_DIR = "mappings"
ACTIVE_FILE = ".active-mapping"
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def safe_name(name):
    n = _SAFE.sub("-", name.strip()).strip(".-")
    return n[:40] or "custom"


def mapping_path(base_dir, name):
    return os.path.join(base_dir, MAPPINGS_DIR, safe_name(name) + ".json")


def save_profile(base_dir, profile, make_active=True):
    """Atomic write (tmp + rename), keeps the previous file as .bak. Returns the path."""
    path = mapping_path(base_dir, profile.name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(profile.to_json(), f, indent=2); f.write("\n")
    if os.path.exists(path):
        try: os.replace(path, path + ".bak")
        except OSError: pass
    os.replace(tmp, path)
    if make_active:
        with open(os.path.join(base_dir, ACTIVE_FILE), "w") as f:
            f.write(safe_name(profile.name) + "\n")
    return path


def load_profile_file(path):
    with open(path) as f:
        try: d = json.load(f)
        except ValueError as e: raise MappingError("%s is not valid JSON (%s)" % (os.path.basename(path), e))
    return Profile.from_json(d)


def active_name(base_dir, conf=None):
    """MAPPING= in vitalink.conf wins, then the mapper's last save (.active-mapping). None = old PROFILE/MAP_*."""
    n = (conf or {}).get("MAPPING", "").strip()
    if n.lower() in ("off", "none", "0"): return None
    if n: return n
    try:
        with open(os.path.join(base_dir, ACTIVE_FILE)) as f:
            return f.read().strip() or None
    except OSError:
        return None


def list_profiles(base_dir):
    d = os.path.join(base_dir, MAPPINGS_DIR)
    try: return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json"))
    except OSError: return []
