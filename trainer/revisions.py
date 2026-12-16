"""Immutable archive names shared by storage and the release tools."""

import re

STATE = re.compile(r"state-([0-9]{20})-[a-zA-Z0-9]+\.enc")
DAILY = re.compile(r"backup-[0-9]{4}-[0-9]{2}-[0-9]{2}\.enc")


def ordered_states(names):
    states = sorted(n for n in names if n.startswith("state-") and n.endswith(".enc"))
    if not states:
        raise RuntimeError("No encrypted snapshot. Refusing an empty start.")
    if not all(STATE.fullmatch(n) for n in states):
        raise RuntimeError("Unexpected snapshot names")
    if len({n.split("-")[1] for n in states}) != len(states):
        raise RuntimeError("Concurrent writers detected. Check the vault before resuming.")
    return states
