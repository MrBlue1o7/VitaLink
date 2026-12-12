#!/usr/bin/env python3
"""Which computer this is, and which features belong only on a Steam Deck.

run-vitalink.sh turns fullscreen on with this test:

    grep -qi '^ID=steamos' /etc/os-release

This module uses that same test, so the shell and Python agree. A line matches
when it starts with ID=steamos in any letter case. Quotes are not stripped,
because the shell command does not strip them either. SteamOS writes ID=steamos
with no quotes.

Tests can point VITALINK_OS_RELEASE at another file. Nothing here writes a file.
"""
import os
import re

OS_RELEASE_ENV = "VITALINK_OS_RELEASE"
DEFAULT_OS_RELEASE = "/etc/os-release"

# (name, plain description). Order is the order logs and the doctor use.
DECK_ONLY = (
    ("mirror", "Mirror mode (the Deck's screen on the Vita)"),
    ("lsfg", "frame generation (run-lsfg.sh and Decky LSFG-VK)"),
)

_ID_STEAMOS = re.compile(r"(?im)^ID=steamos")


def os_release_path(path=None):
    if path:
        return path
    return os.environ.get(OS_RELEASE_ENV) or DEFAULT_OS_RELEASE


def is_steamos(path=None):
    """True when os-release has a line the shell would match with grep -qi '^ID=steamos'."""
    try:
        with open(os_release_path(path), errors="replace") as handle:
            text = handle.read()
    except OSError:
        return False
    return _ID_STEAMOS.search(text) is not None


def deck_only_features():
    """Names of features that run on SteamOS and are skipped everywhere else."""
    return [name for name, _text in DECK_ONLY]


def feature_blurb(name):
    for feature, text in DECK_ONLY:
        if feature == name:
            return text
    return name


def deck_feature_allowed(name):
    """Mirror and frame generation run only on SteamOS. Every other name is allowed."""
    if name in deck_only_features():
        return is_steamos()
    return True


def skip_line(name):
    """One log line when a Deck-only feature is not started."""
    return ("vitalink: %s is a Steam Deck feature, so it is skipped on this computer. "
            "Video, audio and controls are unchanged." % feature_blurb(name))
