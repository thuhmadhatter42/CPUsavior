"""houselog.py: error logging for a Python CLI or server. Copy it in; `import houselog`.

House rule: everything we build logs its errors. This gives a Python program the same log the native apps
have: ~/Library/Logs/<App>/<app>.log, rotating (5 MB x 3), local time with its offset, secrets stripped,
and an uncaught exception lands in the log before the program dies.

    import houselog
    log = houselog.setup("My Tool")            # once, at start
    log.info("export: wrote %s", path)
    log.error("export: could not write %s: %s", path, err)

`setup(app, directory=None, also_stderr=True)`:
  the folder is `directory`, else $<APP>_LOG_DIR (APP upper-cased, spaces -> _), else ~/Library/Logs/<app>.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import re
import sys
import time

_PATTERNS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "sk-ant-***"),
    (re.compile(r"am_[a-z]{2}_[A-Za-z0-9_\-]{8,}"), "am_***"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1***"),
    (re.compile(r"(?i)(basic\s+)[A-Za-z0-9+/=]{8,}"), r"\1***"),
    (re.compile(r"""(?i)((?:access|refresh|id)_token|client_secret|secret|password|api[_-]?key)(["']?\s*[:=]\s*["']?)[^"'\s,&}]+"""), r"\1\2***"),
    (re.compile(r"""(?i)(x-api-key|authorization|cookie)(["']?\s*[:=]\s*["']?)[^"'\s,}]+"""), r"\1\2***"),
]


def redact(text: str) -> str:
    """Strip API keys, auth headers, cookies and passwords from anything that gets logged."""
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class _Formatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):  # local time with its offset (J's rule: local, never UTC)
        t = time.localtime(record.created)
        off = time.strftime("%z", t)
        return time.strftime("%Y-%m-%dT%H:%M:%S", t) + f".{int(record.msecs):03d}{off[:3]}:{off[3:]}"

    def format(self, record):
        return redact(super().format(record))


def log_dir(app: str, directory: str | None = None) -> str:
    if directory:
        return directory
    env = re.sub(r"[^A-Z0-9]+", "_", app.upper()) + "_LOG_DIR"
    return os.environ.get(env) or os.path.expanduser(f"~/Library/Logs/{app}")


def setup(app: str, directory: str | None = None, also_stderr: bool = True, max_bytes: int = 5 * 1024 * 1024) -> logging.Logger:
    """One logger per program. Safe to call twice (the second call returns the same logger)."""
    logger = logging.getLogger(f"house.{app}")
    if logger.handlers:
        return logger
    folder = log_dir(app, directory)
    os.makedirs(folder, exist_ok=True)
    stem = app.lower().replace(" ", "-")
    fmt = _Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.handlers.RotatingFileHandler(os.path.join(folder, f"{stem}.log"), maxBytes=max_bytes, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    if also_stderr:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    def hook(exc_type, exc, tb):  # an uncaught exception is in the log before the program dies
        if not issubclass(exc_type, KeyboardInterrupt):
            logger.error("uncaught %s: %s", exc_type.__name__, exc, exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook
    return logger
