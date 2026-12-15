import time


def _day(now):
    return time.strftime("%Y-%m-%d", time.localtime(now))


def today(state, key, now=None):
    now = time.time() if now is None else now
    entry = state.get(key)
    return entry["n"] if entry and entry["day"] == _day(now) else 0


def bump(state, key, now=None):
    now = time.time() if now is None else now
    state[key] = {"day": _day(now), "n": today(state, key, now) + 1}
