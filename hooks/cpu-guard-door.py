#!/usr/bin/env python3
"""CPU Savior door: PreToolUse Bash hook (PLAN-cpu-guard.md section 2).

Reads the hook JSON on stdin. A heavy command (make, waf, xcodebuild, swift build, npm run build,
build*.sh, headless-browser jobs: real-search render.py, playwright, puppeteer ..., and any command
matching a custom rule in config.json "rules", kind custom) is denied with the exact gated command to send instead:

    eval "$(cpu-guard enter --holder $$ --lane L --who S --label D)" && <original, -j capped>

Never blocks a session on its own failure: any error is logged to $CPU_GUARD_HOME/logs/door-errors.log
and the hook exits 0 with no output, so the command goes through ungated. Python 3.9+, stdlib only.
"""
import collections
import fnmatch
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import signal
import sys
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.realpath(__file__))


def guard_home():
    """The guard's data folder. Same rule as the CLI's guard_home() (a test holds them equal): the door reads
    config.json for custom rules before it loads the CLI, so plain Bash calls never pay the ~30 ms CLI load."""
    return os.environ.get("CPU_GUARD_HOME") or os.path.expanduser("~/.cpu-guard")

# --------------------------------------------------------------------------------------------
# tokenizer: words with their spans in the original text. Quotes, heredoc bodies, comments never
# yield words, so "echo make" and "git commit -m 'run make'" are not heavy.
# --------------------------------------------------------------------------------------------


class Tok(object):
    __slots__ = ("start", "end", "val")

    def __init__(self, start, end, val):
        self.start, self.end, self.val = start, end, val

    def __repr__(self):
        return "Tok(%d,%d,%r)" % (self.start, self.end, self.val)


def _balanced(s, i):
    """s[i] == '(' (after a '$'); return the index just past the matching ')'."""
    depth = 0
    n = len(s)
    j = i
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "'":
            k = s.find("'", j + 1)
            j = (k + 1) if k != -1 else n
            continue
        if c == '"':
            j += 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            j += 1
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _skip_heredocs(s, i, pending):
    n = len(s)
    for delim, strip in pending:
        while i < n:
            eol = s.find("\n", i)
            line = s[i:eol if eol != -1 else n]
            i = eol + 1 if eol != -1 else n
            if (line.lstrip("\t") if strip else line) == delim:
                break
    return i


def tokenize(s):
    """-> list of segments, each a list of Tok. Segments split on ; & | ( ) backtick newline."""
    segs, seg = [], []
    n = len(s)
    i = 0
    state = {"ws": None, "buf": []}
    pending = []

    def begin(at):
        if state["ws"] is None:
            state["ws"] = at

    def end_word(at):
        if state["ws"] is not None:
            seg.append(Tok(state["ws"], at, "".join(state["buf"])))
            state["ws"] = None
            state["buf"] = []

    def end_seg():
        if seg:
            segs.append(list(seg))
            del seg[:]

    while i < n:
        c = s[i]
        if c in " \t":
            end_word(i)
            i += 1
        elif c == "\n":
            end_word(i)
            end_seg()
            i += 1
            if pending:
                i = _skip_heredocs(s, i, pending)
                pending = []
        elif c == "\\":
            if i + 1 < n and s[i + 1] == "\n":
                i += 2  # line continuation
            else:
                begin(i)
                if i + 1 < n:
                    state["buf"].append(s[i + 1])
                i += 2
        elif c == "'":
            begin(i)
            j = s.find("'", i + 1)
            if j == -1:
                j = n
            state["buf"].append(s[i + 1:j])
            i = j + 1
        elif c == '"':
            begin(i)
            j = i + 1
            while j < n and s[j] != '"':
                j += 2 if s[j] == "\\" else 1
            state["buf"].append(re.sub(r'\\(["\\$`])', r"\1", s[i + 1:j]))
            i = j + 1
        elif c == "$" and i + 1 < n and s[i + 1] == "'":
            begin(i)
            j = i + 2
            while j < n and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            state["buf"].append(s[i + 2:j])
            i = j + 1
        elif c == "$" and i + 1 < n and s[i + 1] == "(":
            flaggy = (state["ws"] is not None and "".join(state["buf"]).startswith("-")) or \
                     (state["ws"] is None and seg and seg[-1].val in ("-j", "--jobs", "-jobs"))
            if flaggy or s[i:i + 3] == "$((":
                begin(i)
                j = _balanced(s, i + 1)
                state["buf"].append(s[i:j])
                i = j
            else:  # command substitution: its inside is a command of its own
                end_word(i)
                end_seg()
                i += 2
        elif c == "$" and i + 1 < n and s[i + 1] == "{":
            begin(i)
            j = s.find("}", i)
            j = n - 1 if j == -1 else j
            state["buf"].append(s[i:j + 1])
            i = j + 1
        elif c == "#" and state["ws"] is None:
            j = s.find("\n", i)
            i = n if j == -1 else j
        elif c == "<" and s[i:i + 2] == "<<" and s[i:i + 3] != "<<<":
            end_word(i)
            j = i + 2
            strip = False
            if j < n and s[j] == "-":
                strip = True
                j += 1
            while j < n and s[j] in " \t":
                j += 1
            if j < n and s[j] in "'\"":
                q = s[j]
                k = s.find(q, j + 1)
                k = n if k == -1 else k
                delim = s[j + 1:k]
                j = k + 1
            else:
                k = j
                while k < n and s[k] not in " \t\n;&|()<>":
                    k += 1
                delim = s[j:k].lstrip("\\")
                j = k
            pending.append((delim, strip))
            i = j
        elif c == "&" and ((i > 0 and s[i - 1] in "<>") or (i + 1 < n and s[i + 1] == ">")):
            begin(i)
            state["buf"].append(c)
            i += 1
        elif c in ";&|()`":
            end_word(i)
            end_seg()
            i += 1
        else:
            begin(i)
            state["buf"].append(c)
            i += 1
    end_word(n)
    end_seg()
    return segs


# --------------------------------------------------------------------------------------------
# heavy detection
# --------------------------------------------------------------------------------------------

ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)
SKIP_KW = ("{", "!", "if", "then", "do", "else", "elif", "while", "until")
FLAG_SKIP = ("time", "command", "exec", "nohup", "builtin")
JVAL = re.compile(r"^(\d+|\$.*|`.*)$")
BUILD = re.compile(r"^build([:\-].*)?$")
TIMEOUT_DUR = re.compile(r"^(\d+(\.\d+)?[smhd]?|\$.*)$")
PYTHON = re.compile(r"^python[0-9.]*$")
RUNNERS = ("npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun")
NODES = ("node", "nodejs")
NODE_INLINE = ("-e", "-p", "--eval", "--print")
VALUE_FLAGS = {
    "npx": ("-p", "--package"),
    "bunx": ("-p", "--package"),
    "pnpx": ("-p", "--package"),
    "npm": ("--prefix", "-w", "--workspace", "-C", "-p", "--package"),
    "pnpm": ("--filter", "-F", "--dir", "-C", "--workspace", "-p", "--package"),
    "yarn": ("--cwd", "-p", "--package"),
    "bun": ("--cwd", "-p", "--package"),
    "node": ("-r", "--require", "--import", "--loader", "--experimental-loader", "-C", "--conditions") + NODE_INLINE,
    "nodejs": ("-r", "--require", "--import", "--loader", "--experimental-loader", "-C", "--conditions") + NODE_INLINE,
}
VALUE_FLAGS["python"] = ("-m", "-c", "-W", "-X", "-Q")
VALUE_FLAGS["playwright"] = ("-c", "--config", "--project", "--reporter", "--add-reporter", "-g", "--grep", "-G", "--grep-invert",
                             "-j", "--workers", "--output", "--shard", "--timeout", "--global-timeout", "--retries",
                             "--repeat-each", "--max-failures", "--tsconfig", "--trace", "--ui-host", "--ui-port",
                             "--test-list", "--test-list-invert", "--last-failed-file", "--update-source-method", "--run-agents")
INLINE_FLAGS = {"node": NODE_INLINE, "nodejs": NODE_INLINE, "python": ("-m", "-c")}
FOREACH_SUBCOMMANDS = ("run", "exec", "node", "install", "add", "remove", "up", "pack", "info", "version", "npm", "dlx")
FOREACH_VALUE_FLAGS = ("--include", "--exclude", "--from", "-j", "--jobs")
RUNNER_WORDS = ("exec", "dlx", "x", "run")
NODE_EXT = (".js", ".mjs", ".cjs")
TSC_TOOLS = ("tsc", "vue-tsc")
TSC_LIGHT = ("-v", "-h", "--help", "--version")
BROWSER_PW_SUB = ("test", "screenshot", "pdf", "open", "codegen", "cr", "ff", "wk")
LIGHT = {
    "make": ("-n", "--dry-run", "--just-print", "--recon", "-p", "--print-data-base", "-v", "--version", "-h", "--help", "-q", "--question"),
    "ninja": ("-t", "--version", "-h", "--help"),
    "waf": ("-h", "--help", "--version"),
    "xcodebuild": ("-list", "-version", "-showsdks", "-showBuildSettings", "-showBuildSettingsForIndex", "-showDestinations",
                   "-showTestPlans", "-help", "-usage", "-checkFirstLaunchStatus", "-runFirstLaunch"),
    "ctest": ("-N", "--show-only", "--version", "-h", "--help"),
}


def strip_prefix(seg):
    """Index of the first real command word, plus leading VAR=val assignments."""
    i, n, env = 0, len(seg), {}
    while i < n:
        v = seg[i].val
        m = ASSIGN.match(v)
        if m:
            env[m.group(1)] = m.group(2)
            i += 1
        elif v in SKIP_KW:
            i += 1
        elif v in FLAG_SKIP:
            i += 1
            while i < n and seg[i].val.startswith("-"):
                i += 1
        elif v == "nice":
            i += 1
            if i < n and seg[i].val == "-n":
                i += 2
            elif i < n and re.match(r"^-\d+$", seg[i].val):
                i += 1
        elif v == "env":
            i += 1
            while i < n and (ASSIGN.match(seg[i].val) or seg[i].val.startswith("-")):
                m = ASSIGN.match(seg[i].val)
                if m:
                    env[m.group(1)] = m.group(2)
                i += 2 if seg[i].val in ("-u", "-S", "-C", "-P") else 1
        elif v == "caffeinate":
            i += 1
            while i < n and seg[i].val.startswith("-"):
                i += 2 if seg[i].val in ("-t", "-w") else 1
        elif v == "arch":
            i += 1
            while i < n and seg[i].val.startswith("-"):
                i += 1
        elif v in ("timeout", "gtimeout"):
            i += 1
            while i < n and seg[i].val.startswith("-"):
                i += 2 if seg[i].val in ("-k", "-s", "--kill-after", "--signal") else 1
            if i < n and TIMEOUT_DUR.match(seg[i].val):
                i += 1
        elif v == "xcrun":
            i += 1
            while i < n and seg[i].val.startswith("-"):
                i += 2 if seg[i].val in ("-sdk", "--sdk", "-toolchain", "--toolchain") else 1
        else:
            break
    return i, env


def _in_real_search(path, cwd):
    parts = path.split("/")
    if "real-search" in parts[:-1]:
        return True
    return len(parts) == 1 and bool(cwd) and "real-search" in cwd.split("/")


def _arg_start(name, args, words=()):
    key = "python" if PYTHON.match(name) else name
    valued = VALUE_FLAGS.get(key, ())
    inline_flags = INLINE_FLAGS.get(key, ())
    k, inline, foreach = 0, False, False
    while k < len(args):
        a = args[k]
        if a in valued:
            inline = inline or a in inline_flags
            k += 2
        elif key == "yarn" and a == "workspace":
            k += 2
        elif key == "yarn" and a == "workspaces":
            k += 1
            if k < len(args) and args[k] == "foreach":
                k += 1
                foreach = True
                valued = valued + FOREACH_VALUE_FLAGS
        elif foreach and a == "--since":
            k += 1
            if k < len(args) and not args[k].startswith("-") and args[k] not in FOREACH_SUBCOMMANDS:
                k += 1
        elif a.startswith("-") or a in words:
            inline = inline or (key in NODES and a.startswith(("--eval=", "--print="))) \
                or (key == "python" and not a.startswith("--") and a[:2] in inline_flags)
            k += 1
        else:
            break
    return k, inline


def _package_tool(name, args):
    if name == "corepack":
        k, _ = _arg_start(name, args)
        return _package_tool(os.path.basename(args[k]), args[k + 1:]) if k < len(args) else (None, [])
    if name in NODES:
        k, inline = _arg_start(name, args)
        if inline or k >= len(args):
            return None, []
        script = os.path.basename(args[k])
        return (os.path.splitext(script)[0] if script.endswith(NODE_EXT) else script), args[k + 1:]
    if name not in RUNNERS:
        return name, args
    k, _ = _arg_start(name, args, RUNNER_WORDS)
    if k < len(args):
        return os.path.basename(args[k]), args[k + 1:]
    return None, []


def _builds_script(name, args):
    k, _ = _arg_start(name, args)
    if k >= len(args):
        return False
    sub = args[k]
    if sub in ("run", "run-script"):
        j, _ = _arg_start(name, args[k + 1:])
        script = args[k + 1 + j:k + 2 + j]
        return bool(script) and BUILD.match(script[0]) is not None
    return name != "npm" and BUILD.match(sub) is not None


def _browser_job(name, args, cwd):
    if PYTHON.match(name):
        k, inline = _arg_start(name, args)
        if inline or k >= len(args):
            return False
        rest = [a for a in args[k:] if not a.startswith("-")]
        script = rest[0]
        base = os.path.basename(script)
        if not _in_real_search(script, cwd):
            return False
        if base == "render.py":
            return True
        return base == "search.py" and len(rest) > 1 and rest[1] in ("google", "yandex")
    if name in NODES:
        k, inline = _arg_start(name, args)
        return not inline and k < len(args) and re.search(r"puppeteer|playwright", args[k], re.I) is not None
    tool, rest = _package_tool(name, args)
    if tool == "playwright":
        k, _ = _arg_start("playwright", rest)
        return k < len(rest) and rest[k] in BROWSER_PW_SUB
    return False


def valid_rules(raw, log=None):
    """Custom rules (config.json "rules") that are well formed. A bad entry or a bad list is skipped and
    logged, never raised: a broken rule must not break the door (fail open).
    Entry: {"id": str, "comm": str} or {"id": str, "match": str}, optional "label"."""
    out = []
    if raw is None:
        return out
    if not isinstance(raw, list):
        if log:
            log("rules is not a list (%s); ignoring all custom rules" % type(raw).__name__)
        return out
    for n, r in enumerate(raw):
        has_comm = isinstance(r, dict) and isinstance(r.get("comm"), str) and bool(r["comm"].strip())
        has_match = isinstance(r, dict) and isinstance(r.get("match"), str) and bool(r["match"].strip())
        ok = isinstance(r, dict) and isinstance(r.get("id"), str) and bool(r["id"]) and has_comm != has_match
        if not ok:
            if log:
                log("rule #%d is malformed (%r); ignoring it" % (n, str(r)[:80]))
            continue
        d = {"id": r["id"], "label": r.get("label") if isinstance(r.get("label"), str) else ""}
        if has_comm:
            d["comm"] = r["comm"].strip()
        else:
            d["match"] = r["match"].strip()
        out.append(d)
    return out


def read_rules(log=None):
    """The valid custom rules from config.json, read only. No file = no rules; any other trouble -> [] and a log line."""
    try:
        with open(os.path.join(guard_home(), "config.json")) as f:
            txt = f.read()
    except FileNotFoundError:
        return []
    except (IOError, OSError) as e:
        if log:
            log("config.json unreadable for rules (%s: %s); custom rules off" % (type(e).__name__, e))
        return []
    try:
        if not txt.strip():
            return []
        cfg = json.loads(txt)
        if not isinstance(cfg, dict):
            raise ValueError("config is not an object")
        return valid_rules(cfg.get("rules"), log)
    except Exception as e:
        if log:
            log("config.json unreadable for rules (%s: %s); custom rules off" % (type(e).__name__, e))
        return []


def rule_matches(rule, name, text):
    """name = the command's program name, text = the whole command line (program + args, single spaces).
    comm rule: program name equals it. match rule: fnmatch glob on the command line; a glob with no
    wildcard characters is a substring match."""
    if "comm" in rule:
        return name == rule["comm"]
    g = rule["match"]
    if not any(c in g for c in "*?["):
        g = "*" + g + "*"
    return fnmatch.fnmatchcase(text, g)


def custom_rule(name, text, rules):
    for r in rules or ():
        if rule_matches(r, name, text):
            return r
    return None


def gate_rule_name(kind, rule):
    """The rule that gates a command, as procs names it: builtin:<kind>, or custom:<rule id> when a custom rule matched."""
    return ("custom:%s" % rule["id"]) if rule is not None else ("builtin:%s" % kind)


class Hit(collections.namedtuple("Hit", "kind tool sub rule")):
    __slots__ = ()

    def gate_rule(self):
        return gate_rule_name(self.kind, self.rule)


SHELLS = ("sh", "bash", "zsh", "dash", "ksh")


def shell_c_text(name, args):
    if name not in SHELLS:
        return None
    k, has_c = 0, False
    while k < len(args) and args[k][:1] in ("-", "+") and args[k] != "--":
        a = args[k]
        if a in ("-o", "+o", "-O", "+O"):
            k += 2
            continue
        if not a.startswith("--") and "c" in a[1:]:
            has_c = True
        k += 1
    return args[k] if has_c and k < len(args) else None


INFO_FLAGS = ("--help", "-h", "--version")
PASS_THROUGH = ("--", "-args")


def own_flags(args):
    for k, a in enumerate(args):
        if a in PASS_THROUGH:
            return args[:k]
    return args


def info_call(name, args):
    return any(a in INFO_FLAGS for a in own_flags(args))


def classify(seg, i, cwd="", rules=None):
    vals = [t.val for t in seg[i:]]
    inner = shell_c_text(os.path.basename(vals[0]), vals[1:]) if vals else None
    if inner is not None:
        hits = analyze(inner, rules)[1]
        return Hit(hits[0][1].kind, None, None, hits[0][1].rule) if hits else None
    if vals and info_call(os.path.basename(vals[0]), vals[1:]):
        if rules and custom_rule(os.path.basename(vals[0]), " ".join(vals), rules) is not None:
            door_error("door: help/version call passed ungated, skipping custom rule: %s" % " ".join(vals)[:200])
        return None
    hit = _classify_builtin(seg, i, cwd)
    if hit is None and rules:
        r = custom_rule(os.path.basename(vals[0]), " ".join(vals), rules) if vals else None
        if r is not None:
            return Hit("custom", i, i, r)
    return hit


def _builtin(kind, tool, sub):
    return Hit(kind, tool, sub, None)


def _classify_builtin(seg, i, cwd=""):
    vals = [t.val for t in seg[i:]]
    if not vals:
        return None
    name = os.path.basename(vals[0])
    args = vals[1:]
    if _browser_job(name, args, cwd):
        return _builtin("browser", i, i)
    tool, rest = _package_tool(name, args)
    if tool in TSC_TOOLS:
        return None if any(a in TSC_LIGHT for a in own_flags(rest)) else _builtin("tsc", i, i)
    if PYTHON.match(name) and args and os.path.basename(args[0]) == "waf":
        return _builtin("waf", i + 1, i + 1) if not any(a in LIGHT["waf"] for a in own_flags(args[1:])) else None
    if name in ("sh", "bash", "zsh") and args and not args[0].startswith("-") and fnmatch.fnmatch(os.path.basename(args[0]), "build*.sh"):
        return _builtin("script", i + 1, i + 1)
    if name in ("make", "gmake"):
        return None if any(a in LIGHT["make"] for a in own_flags(args)) else _builtin("make", i, i)
    if name in ("ninja", "waf", "xcodebuild", "ctest"):
        return None if any(a in LIGHT[name] for a in own_flags(args)) else _builtin(name, i, i)
    if name == "swift":
        return _builtin("swift", i, i + 1) if args and args[0] in ("build", "test") else None
    if name == "cargo":
        k = 0
        while k < len(args) and args[k].startswith("+"):
            k += 1
        return _builtin("cargo", i, i + 1 + k) if k < len(args) and args[k] in ("build", "test", "run", "bench", "install") else None
    if name == "cmake":
        return _builtin("cmake", i, i) if "--build" in args else None
    if name == "go":
        return _builtin("go", i, i + 1) if args and args[0] in ("build", "test") else None
    if name in ("npm", "pnpm", "yarn", "bun"):
        return _builtin("node", i, i) if _builds_script(name, args) else None
    if fnmatch.fnmatch(name, "build*.sh"):
        return _builtin("script", i, i)
    return None


JOBS_TXT = '"$CPU_GUARD_JOBS"'


def build_edits(seg, hit):
    kind, tool, sub = hit.kind, hit.tool, hit.sub
    edits = []
    if kind in ("browser", "tsc", "custom") or tool is None:
        return edits
    found = False
    k = tool + 1
    while k < len(seg):
        v = seg[k].val
        nxt = seg[k + 1] if k + 1 < len(seg) else None
        if re.match(r"^-j(\d+|\$.*|`.*)$", v):
            edits.append((seg[k].start, seg[k].end, "-j" + JOBS_TXT))
            found = True
        elif v == "-j":
            if nxt is not None and JVAL.match(nxt.val):
                edits.append((seg[k].start, nxt.end, "-j " + JOBS_TXT))
                k += 1
            else:
                edits.append((seg[k].start, seg[k].end, "-j " + JOBS_TXT))
            found = True
        elif v in ("--jobs", "-jobs", "--parallel") and nxt is not None and JVAL.match(nxt.val):
            edits.append((seg[k].start, nxt.end, v + " " + JOBS_TXT))
            found = True
            k += 1
        elif re.match(r"^--jobs=", v):
            edits.append((seg[k].start, seg[k].end, "--jobs=" + JOBS_TXT))
            found = True
        k += 1
    if not found:
        if kind == "xcodebuild":
            edits.append((seg[tool].end, seg[tool].end, " -jobs " + JOBS_TXT))
        elif kind in ("swift", "ninja"):
            at = seg[sub].end
            edits.append((at, at, " -j " + JOBS_TXT))
    return edits


def apply_edits(cmd, edits):
    for a, b, t in sorted(edits, key=lambda e: e[0], reverse=True):
        cmd = cmd[:a] + t + cmd[b:]
    return cmd


def follow_cd(seg, cwd):
    """THE one place `cd X` / `pushd X` is understood: the directory after this segment runs, given the one before.
    Lexical (the shell is not asked): `~` and env variables expand, a relative path joins `cwd` ("" = not known).
    A target that cannot be followed (`cd -`, a flag, a glob, an unset variable, backticks) leaves cwd as it was."""
    i, _ = strip_prefix(seg)
    if not (i + 1 < len(seg) and seg[i].val in ("cd", "pushd")):
        return cwd
    t = os.path.expandvars(os.path.expanduser(seg[i + 1].val))
    if t.startswith("-") or re.search(r"[$`*?]", t):
        return cwd
    return os.path.normpath(t if os.path.isabs(t) else os.path.join(cwd, t))


def effective_cwd(segs, upto, cwd):
    """The directory the heavy segment `upto` runs in: the session's cwd, then every `cd` before it (follow_cd).
    A followed path that is not a folder here is dropped for the session's cwd (the lane comes from a real folder)."""
    start = cwd
    for seg in segs[:upto]:
        cwd = follow_cd(seg, cwd)
    return cwd if os.path.isdir(cwd) else start


def analyze(cmd, rules=None):
    """-> (segments, hits) where each hit is (seg_index, Hit, env). The directory a segment runs in comes from
    follow_cd, starting "" (only a `cd` inside the command counts, e.g. into real-search)."""
    segs = tokenize(cmd)
    hits = []
    cwd = ""
    for si, seg in enumerate(segs):
        i, env = strip_prefix(seg)
        if i < len(seg):
            c = classify(seg, i, cwd, rules)
            if c:
                hits.append((si, c, env))
        cwd = follow_cd(seg, cwd)
    return segs, hits


# --------------------------------------------------------------------------------------------
# the CLI, logging, output
# --------------------------------------------------------------------------------------------


CLI_LAYOUTS = (os.path.join("..", "scripts", "cpu-guard"),
               os.path.join("..", "bin", "cpu-guard"))
_CLI = []


def cli_path():
    for rel in CLI_LAYOUTS:
        c = os.path.join(HERE, rel)
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def cli_module():
    if not _CLI:
        path = cli_path()
        if path is None:
            raise RuntimeError("cpu-guard CLI not found beside the hook (looked for %s)" % ", ".join(CLI_LAYOUTS))
        loader = importlib.machinery.SourceFileLoader("cpu_guard_cli", path)
        spec = importlib.util.spec_from_loader("cpu_guard_cli", loader)
        entry = importlib.util.module_from_spec(spec)
        loader.exec_module(entry)
        _CLI.append(entry.attach())
    return _CLI[0]


def emergency_log(msg):
    """The last resort, only when the CLI (and with it the house log) cannot load: one plain line."""
    try:
        d = os.path.join(guard_home(), "logs")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "door-errors.log"), "a") as f:
            f.write("%s ERROR %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S%z"), msg))
    except Exception:
        pass


def door_error(msg):
    try:
        cli_module().log.get_log("door-errors").error(msg)
    except Exception as e:
        emergency_log("%s (house log unavailable: %s: %s)" % (msg, type(e).__name__, e))


def _rules_log(msg):
    """A bad rule is logged, but at most once every 5 minutes (the door runs on every Bash call)."""
    try:
        stamp = os.path.join(guard_home(), "logs", ".rules-warned")
        try:
            if time.time() - os.path.getmtime(stamp) < 300:
                return
        except OSError:
            pass
        door_error("door: " + msg)
        os.makedirs(os.path.dirname(stamp), exist_ok=True)
        with open(stamp, "w") as f:
            f.write(msg[:200])
    except Exception:
        pass


def display_path(p):
    home = os.path.expanduser("~")
    if p.startswith(home + os.sep):
        rest = p[len(home):]
        if shlex.quote(rest) == rest:
            return "~" + rest
    return shlex.quote(p)


def run():
    raw = sys.stdin.read()
    if not raw.strip():
        return None
    data = json.loads(raw)
    if data.get("tool_name") != "Bash":
        return None
    ti = data.get("tool_input") or {}
    cmd = ti.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    if os.environ.get("CPU_GUARD_HELD") == "1":
        return None
    if "cpu-guard enter" in cmd or "cpu-guard run" in cmd:
        return None
    segs, hits = analyze(cmd, read_rules(_rules_log))
    if not hits:
        return None

    try:
        cli = cli_module()

        cwd = data.get("cwd") or os.getcwd()
        si, hit, env = hits[0]
        cwd = effective_cwd(segs, si, cwd)
        lane = cli.lanes.resolve_lane(env.get("CPU_GUARD_LANE"), cwd)
        who = str(data.get("session_id") or "")[:8]
        label = (ti.get("description") or "").strip()
        if not label:
            seg = segs[si]
            label = cmd[seg[0].start:seg[-1].end]
        label = cli.lanes.clean_label(label)

        edits = []
        for hsi, h, _ in hits:
            edits.extend(build_edits(segs[hsi], h))
        rewritten = apply_edits(cmd, edits)

        try:
            line = cli.admission.preview(lane)
        except Exception as e:
            door_error("door: could not read the line (%s: %s); gated anyway (enter, the one writer, sorts the files out)" % (type(e).__name__, e))
            line = None

        cores = "--cores %d " % line["place"]["needs"] if line else ""
        gated = 'eval "$(%s enter --holder $$ --lane %s %s--who %s --label %s)" && %s' % (
            display_path(cli_path()), shlex.quote(lane), cores, shlex.quote(who), shlex.quote(label), rewritten)
        reason = ("CPU Savior: heavy command, so it waits its turn in line (lane %s). It goes in when the Mac has its cores free. "
                  "Send exactly this instead%s:\n%s" % (lane, " (change --cores N if the job needs another size)" if line else "", gated))
        if line is None:
            ctx = ("The line could not be read just now (logged). You are not in line until you send the gated command. "
                   "Use run_in_background: true; do not retry it once sent.")
        else:
            place = line["place"]
            ctx = "%s; %d running. You are not in line until you send the gated command; once sent, do not retry it." % (
                cli.say.place_text(place, "you'll be"), line["running"])
            if place["ahead"] or place["wait"]["blocked_by"] != "ready":
                ctx += " Use run_in_background: true; it prints \"you're in\" when your turn comes."
            else:
                ctx += " It starts at once."
        cli.log.info("door: gated lane=%s who=%s place=%s label=%r" % (lane, who, line["place"]["position"] if line else "?", label))
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": reason, "additionalContext": ctx}}
    except Exception as e:
        door_error("door: %s: %s; command passes ungated" % (type(e).__name__, e))
        return None


def _alarm(signum, frame):
    raise TimeoutError("door took more than 3 s")


def main():
    out = None
    try:
        signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(3)
        out = run()
        signal.alarm(0)
    except BaseException as e:  # fail open, always
        signal.alarm(0)
        door_error("door: %s: %s; command passes ungated" % (type(e).__name__, e))
        out = None
    if out is not None:
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
