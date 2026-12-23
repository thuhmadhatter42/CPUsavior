#!/usr/bin/env python3
import collections
import fnmatch
import functools
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.realpath(__file__))


def guard_home():
    return os.environ.get("CPU_GUARD_HOME") or os.path.expanduser("~/.cpu-guard")


class Tok(object):
    __slots__ = ("start", "end", "val", "raw")

    def __init__(self, start, end, val, raw):
        self.start, self.end, self.val, self.raw = start, end, val, raw

    def __repr__(self):
        return "Tok(%d,%d,%r)" % (self.start, self.end, self.val)


HEREDOC_END = " \t\n;&|()<>"


def heredoc_head(s, i, n):
    j = i + 2
    strip = s[j:j + 1] == "-"
    j += strip
    while j < n and s[j] in " \t":
        j += 1
    if j < n and s[j] in "'\"":
        k = s.find(s[j], j + 1, n)
        k = n if k == -1 else k
        return (s[j + 1:k], strip), min(k + 1, n)
    k = j
    while k < n and s[k] not in HEREDOC_END:
        k += 1
    return (s[j:k].lstrip("\\"), strip), k


def opens_heredoc(s, i):
    return s[i:i + 2] == "<<" and s[i:i + 3] != "<<<"


COMMAND_NEXT = re.compile(r"(?:^|[;&|({\n]|\b(?:do|then|else))[ \t]*$")


def word_at(s, j, word):
    end = j + len(word)
    return s[j:end] == word and not s[j - 1:j].isalnum() and not (s[end:end + 1].isalnum() or s[end:end + 1] == "_")


def drive(frame, first, done):
    stack = [(first, frame(*first))]
    while stack:
        key, running = stack[-1]
        try:
            wanted = next(running)
        except StopIteration as stop:
            done.setdefault(key, stop.value)
            stack.pop()
            continue
        if wanted not in done:
            stack.append((wanted, frame(*wanted)))


Char = collections.namedtuple("Char", "val start end live run")


def raw_chars(s, start, end, spans=()):
    run = {p for a, b, _ in spans for p in range(a, b)}
    return [Char(s[p], p, p + 1, True, p in run) for p in range(start, end)]


def closing_backquote(s, i):
    while i < len(s):
        if s[i] == "`":
            return i
        i += 2 if s[i] == "\\" else 1
    return None


BRACE_PATTERN = re.compile(r"\$\{[#!]?(?:[A-Za-z_]\w*|\d+|[@*#?$!-])(?:\[[^]]*\])?[#%/^,]")
BACKQUOTE_ESCAPES = "$`\\"


class Scan(object):
    def __init__(self, s):
        self.s = s
        self.ends = {}

    def opening(self, i, quoted):
        s = self.s
        if s.startswith("$(", i):
            return ("arithmetic" if s.startswith("((", i + 1) else "paren"), i + 2
        if s.startswith("${", i):
            if not quoted:
                return "brace", i + 2
            return ("pattern" if BRACE_PATTERN.match(s, i) else "word"), i + 2
        return None

    def closing(self, i, key, hi):
        s = self.s
        if key is None:
            end = closing_backquote(s, i + 1) if s[i] == "`" else None
            return None if end is None or end >= hi else end + 1
        end = self.ends[key]
        if end is not None and end <= hi:
            return end
        if s[i + 1] != "{":
            return None
        end = s.find("}", i, hi)
        return hi if end == -1 else end + 1

    def known(self, key):
        if key is not None and key not in self.ends:
            drive(self.frame, key, self.ends)
        return key

    def expansion_end(self, i, quoted, hi):
        return self.closing(i, self.known(self.opening(i, quoted)), hi)

    def quoted_end(self, i):
        return self.ends[self.known(("quoted", i))]

    def frame(self, kind, start):
        if kind in ("paren", "arithmetic"):
            return self.paren_frame(kind, start)
        return self.quoted_frame(start) if kind == "quoted" else self.brace_frame(kind, start)

    def paren_frame(self, kind, start):
        s, ends = self.s, self.ends
        n = len(s)
        arithmetic = kind == "arithmetic"
        levels = [[]]
        cases, pending = [], []
        j = start

        def close(end):
            for p in levels.pop():
                ends[kind, p] = end

        while j < n:
            if not cases and not pending:
                if (kind, j) in ends:
                    end = ends[kind, j]
                    if end is None:
                        break
                    close(end)
                    if not levels:
                        return end
                    j = end
                    continue
                levels[-1].append(j)
            c = s[j]
            if c == "\\":
                j += 2
            elif c == "'":
                k = s.find("'", j + 1)
                j = (k + 1) if k != -1 else n
            elif s.startswith("$'", j):
                j = ansi_quoted(s, j + 2, n)[1]
            elif c == '"':
                if ("quoted", j + 1) not in ends:
                    yield "quoted", j + 1
                j = ends["quoted", j + 1]
            elif c == "#" and not arithmetic and s[j - 1] in " \t\n;(":
                k = s.find("\n", j)
                j = n if k == -1 else k
            elif not arithmetic and opens_heredoc(s, j):
                head, j = heredoc_head(s, j, n)
                pending.append(head)
            elif c == "\n" and pending:
                j = _skip_heredocs(s, j + 1, pending, n)
                pending = []
            elif word_at(s, j, "case") and COMMAND_NEXT.search(s, max(0, j - 40), j):
                cases.append(len(levels))
                j += 4
            elif cases and word_at(s, j, "esac"):
                cases.pop()
                j += 4
            elif c == ")" and cases and cases[-1] == len(levels):
                j += 1
            elif c == ")":
                j += 1
                close(j)
                if not levels:
                    return j
            else:
                if c == "(":
                    levels.append([])
                j += 1
        while levels:
            close(None)
        return None

    def quoted_frame(self, start):
        s, ends = self.s, self.ends
        n = len(s)
        j, seen, end = start, [], None
        while j < n and s[j] != '"':
            if ("quoted", j) in ends:
                end = ends["quoted", j]
                break
            seen.append(j)
            if s[j] in "$`":
                key = self.opening(j, True)
                if key is not None and key not in ends:
                    yield key
                found = self.closing(j, key, n)
                if found:
                    j = found
                    continue
            j += 2 if s[j] == "\\" and s[j + 1:j + 2] in ("\n", '"', "\\", "$", "`") else 1
        end = min(j + 1, n) if end is None else end
        for p in seen:
            ends["quoted", p] = end
        return end

    def brace_frame(self, kind, start):
        s, ends = self.s, self.ends
        n = len(s)
        j, seen, end = start, [], None
        while j < n:
            if (kind, j) in ends:
                end = ends[kind, j]
                break
            seen.append(j)
            c = s[j]
            if c == "}":
                end = j + 1
                break
            if c in "$`":
                key = self.opening(j, kind != "brace")
                if key is not None and key not in ends:
                    yield key
                found = self.closing(j, key, n)
                if found:
                    j = found
                    continue
            if c == '"':
                if ("quoted", j + 1) not in ends:
                    yield "quoted", j + 1
                j = ends["quoted", j + 1]
            else:
                j = self.brace_step(j, kind, n)
        for p in seen:
            ends[kind, p] = end
        return end

    def brace_step(self, j, kind, hi):
        s = self.s
        if s[j] == "\\":
            return j + 2
        if s[j] == "'" and kind in ("brace", "pattern"):
            k = s.find("'", j + 1, hi)
            return hi if k == -1 else k + 1
        if s.startswith("$'", j) and kind in ("brace", "pattern"):
            return ansi_quoted(s, j + 2, hi)[1] if kind == "brace" else j + 2
        return j + 1

    def spans(self, i, end, quoted, hi):
        s = self.s
        out, regions = [], []
        kind = "quoted" if quoted else "brace"
        found, j = (i, end), i
        while found or regions:
            if found:
                i, end = found
                found = None
                if s[i] == "`":
                    out.append((i + 1, end - 1, BACKQUOTE_ESCAPES + ('"' if kind == "quoted" else "")))
                    j = end
                elif s[i + 1] == "(":
                    if s.startswith("((", i + 1) and self.ends.get(("arithmetic", i + 3)) == end - 1:
                        regions.append((end, end, "word"))
                        j = i + 3
                    else:
                        out.append((i + 2, end - 1, None))
                        j = end
                else:
                    inner, at = self.opening(i, kind != "brace")
                    j = end
                    if self.ends[inner, at] == end:
                        regions.append((end - 1, end, inner))
                        j = at
                continue
            close, after, kind = regions[-1]
            if j >= close:
                regions.pop()
                j = after
                kind = regions[-1][2] if regions else ("quoted" if quoted else "brace")
                continue
            if s[j] in "$`":
                stop = self.expansion_end(j, kind != "brace", hi)
                if stop:
                    found = (j, stop)
                    continue
            if s[j] == '"' and kind != "quoted":
                stop = min(self.quoted_end(j + 1), hi)
                regions.append((stop - 1, stop, "quoted"))
                j += 1
            else:
                j = self.brace_step(j, kind, hi)
        return out

    def quoted(self, i, hi):
        s = self.s
        items, subs = [], []
        while i < hi and s[i] != '"':
            end = self.expansion_end(i, True, hi) if s[i] in "$`" else None
            if end:
                subs.extend(self.spans(i, end, True, hi))
                items.append((i, end, None))
                i = end
            elif s[i] == "\\" and s[i + 1:i + 2] == "\n":
                i += 2
            elif s[i] == "\\" and i + 1 < hi and s[i + 1] in '"\\$`':
                items.append((i, i + 2, s[i + 1]))
                i += 2
            else:
                items.append((i, i + 1, s[i]))
                i += 1
        return items, min(i + 1, hi), subs


def quoted_chars(scan, i):
    s = scan.s
    items, end, subs = scan.quoted(i, len(s))
    chars = []
    for a, b, val in items:
        if val is None:
            chars.extend(raw_chars(s, a, b, subs))
        else:
            live = b - a == 1 and val in "$`"
            chars.append(Char(val, a, b, live, False))
    return chars, end


ANSI = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
        "\\": "\\", "'": "'", '"': '"', "?": "?"}
ANSI_CODE = re.compile(r"\\(?:([0-7]{1,3})|x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8}))")


def ansi_quoted(s, i, n):
    chars = []
    while i < n and s[i] != "'":
        val, end = s[i], i + 1
        if val == "\\" and end < n:
            code = ANSI_CODE.match(s, i)
            if code:
                digits = next(g for g in code.groups() if g)
                number = int(digits, 8 if code.group(1) else 16)
                val, end = chr(number) if number < 0x110000 else "\ufffd", code.end()
            elif s[end] in ANSI:
                val, end = ANSI[s[end]], end + 1
        chars.append(Char(val, i, end, False, False))
        i = end
    return chars, min(i + 1, n)


def _skip_heredocs(s, i, pending, n):
    for delim, strip in pending:
        while i < n:
            eol = s.find("\n", i, n)
            line = s[i:eol if eol != -1 else n]
            i = eol + 1 if eol != -1 else n
            if (line.lstrip("\t") if strip else line) == delim:
                break
    return i


class View(collections.namedtuple("View", "at depth")):
    __slots__ = ()

    def outer(self, edit):
        a, b, text = edit
        for _ in range(self.depth):
            text = re.sub(r"([\\`])", r"\\\1", text)
        return self.at[a], self.at[b], text


class Seg(list):
    nested = False
    view = None

    def outer(self, edit):
        return edit if self.view is None else self.view.outer(edit)

    def written(self, cmd):
        start, end, _ = self.outer((self[0].start, self[-1].end, ""))
        return cmd[start:end]


def unescaped(s, lo, hi, escapes, view):
    text, at = [], []
    i = lo
    while i < hi:
        at.append(i)
        if s[i] == "\\" and i + 1 < hi and s[i + 1] in escapes:
            i += 1
        text.append(s[i])
        i += 1
    at.append(hi)
    if view is not None:
        at = [view.at[p] for p in at]
    return "".join(text), View(at, 1 if view is None else view.depth + 1)


def tokenize_level(scan, lo, n, view, nested):
    s = scan.s
    found_here, seg, subs, buf = [], Seg(), [], []
    i = lo
    word = None
    pending = []

    def end_word(at):
        nonlocal word
        if word is not None:
            seg.append(Tok(word, at, "".join(buf), s[word:at]))
            word = None
            del buf[:]

    def end_seg():
        nonlocal seg
        found_here.extend(subs)
        del subs[:]
        if seg:
            seg.nested, seg.view = nested, view
            found_here.append(seg)
            seg = Seg()

    while i < n:
        c = s[i]
        found = scan.expansion_end(i, False, n) if c in "$`" else None
        if c in " \t":
            end_word(i)
            i += 1
        elif c == "\n":
            end_word(i)
            end_seg()
            i += 1
            if pending:
                i = _skip_heredocs(s, i, pending, n)
                pending = []
        elif c == "\\" and s[i + 1:i + 2] == "\n":
            i += 2
        elif c == "#" and word is None:
            j = s.find("\n", i, n)
            i = n if j == -1 else j
        elif opens_heredoc(s, i):
            end_word(i)
            head, i = heredoc_head(s, i, n)
            pending.append(head)
        elif c in ";|()" or c == "`" and not found or c == "&" and not (s[i - 1:i] in ("<", ">") or s[i + 1:i + 2] == ">"):
            end_word(i)
            end_seg()
            i += 1
        elif s[i:i + 2] == "$(" and not found:
            end_word(i)
            end_seg()
            i += 2
        else:
            word = i if word is None else word
            if found:
                buf.append(s[i:found])
                subs.extend(scan.spans(i, found, False, n))
                i = found
            elif c == "\\":
                buf.append(s[i + 1:min(i + 2, n)])
                i += 2
            elif c == "'":
                j = s.find("'", i + 1, n)
                j = n if j == -1 else j
                buf.append(s[i + 1:j])
                i = j + 1
            elif s[i:i + 2] == "$'":
                chars, i = ansi_quoted(s, i + 2, n)
                buf.extend(ch.val for ch in chars)
            elif c == '"':
                items, i, inner = scan.quoted(i + 1, n)
                buf.extend(s[a:b] if val is None else val for a, b, val in items)
                subs.extend(inner)
            else:
                buf.append(c)
                i += 1
    end_word(n)
    end_seg()
    return found_here


def tokenize(s):
    segs = []
    top = Scan(s)
    levels = [(top, None, iter(tokenize_level(top, 0, len(s), None, False)))]
    while levels:
        scan, view, items = levels[-1]
        item = next(items, None)
        if item is None:
            levels.pop()
        elif isinstance(item, Seg):
            segs.append(item)
        else:
            lo, hi, escapes = item
            if escapes:
                text, view = unescaped(scan.s, lo, hi, escapes, view)
                scan, lo, hi = Scan(text), 0, len(text)
            levels.append((scan, view, iter(tokenize_level(scan, lo, hi, view, True))))
    return segs


ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)$", re.S)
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
VALUE_FLAGS["nice"] = ("-n",)
VALUE_FLAGS["env"] = ("-u", "-S", "-C", "-P")
VALUE_FLAGS["caffeinate"] = ("-t", "-w")
VALUE_FLAGS["timeout"] = VALUE_FLAGS["gtimeout"] = ("-k", "-s", "--kill-after", "--signal")
VALUE_FLAGS["xcrun"] = ("-sdk", "--sdk", "-toolchain", "--toolchain")
VALUE_FLAGS["sudo"] = ("-C", "-D", "-g", "-h", "-p", "-R", "-r", "-t", "-T", "-U", "-u", "--close-from", "--chdir", "--group",
                       "--host", "--prompt", "--chroot", "--role", "--type", "--command-timeout", "--other-user", "--user")
VALUE_FLAGS["xargs"] = ("-E", "-I", "-J", "-L", "-n", "-P", "-R", "-S", "-s", "-a", "-d", "--arg-file", "--delimiter",
                        "--max-args", "--max-procs", "--max-chars")
VALUE_FLAGS["uv"] = ("--with", "--with-editable", "--with-requirements", "--extra", "--group", "--only-group", "--no-group", "--env-file",
                     "--python", "-p", "--project", "--directory", "--package", "--index", "--default-index", "--index-url", "-i",
                     "--extra-index-url", "--find-links", "-f", "--resolution", "--prerelease", "--cache-dir", "--config-file", "--from")
VALUE_FLAGS["poetry"] = ("-C", "--directory", "-P", "--project")
RUN_IN_VENV = {"uv": ("run",), "uvx": (), "poetry": ("run",), "pipenv": ("run",), "pdm": ("run",)}
CLUSTERED = ("sudo", "xargs")
WRAPPERS = FLAG_SKIP + ("nice", "env", "caffeinate", "arch", "timeout", "gtimeout", "xcrun", "sudo", "xargs")
WRAPPER_POSITIONAL = {"timeout": TIMEOUT_DUR, "gtimeout": TIMEOUT_DUR}
FOREACH_VALUE_FLAGS = ("--include", "--exclude", "--from", "-j", "--jobs")
RUNNER_WORDS = ("exec", "dlx", "x", "run")
NODE_EXT = (".js", ".mjs", ".cjs")
TSC_TOOLS = ("tsc", "vue-tsc")
TSC_LIGHT = ("-v", "-h", "--help", "--version")
BROWSER_PW_SUB = ("test", "screenshot", "pdf", "open", "codegen", "cr", "ff", "wk")
LIGHT = {
    "make": ("-n", "--dry-run", "--just-print", "--recon", "-p", "--print-data-base", "-v", "--version", "-h", "--help", "-q", "--question"),
    "ninja": ("-t", "-n", "--dry-run", "--version", "-h", "--help"),
    "waf": ("-h", "--help", "--version"),
    "xcodebuild": ("-list", "-version", "-showsdks", "-showBuildSettings", "-showBuildSettingsForIndex", "-showDestinations",
                   "-showTestPlans", "-help", "-usage", "-checkFirstLaunchStatus", "-runFirstLaunch"),
    "ctest": ("-N", "--show-only", "--version", "-h", "--help"),
}


SHORT_LIGHT = {"make": ("npvhq", "CfIjloOWE"), "gmake": ("npvhq", "CfIjloOWE"), "ninja": ("nth", "Cfjkldw")}


def light_call(tool, args):
    light, valued = SHORT_LIGHT.get(tool, ("", ""))
    for a in own_flags(args):
        if a in LIGHT["make" if tool == "gmake" else tool]:
            return True
        if a[:1] != "-" or a[1:2] == "-":
            continue
        for c in a[1:]:
            if c in light:
                return True
            if c in valued or not c.isalpha():
                break
    return False


def flag_letters(a, valued):
    if a[:1] != "-" or a[1:2] == "-":
        return ""
    out = ""
    for c in a[1:]:
        out += c
        if "-" + c in valued:
            break
    return out


def only_looks_up(wrapper, flags):
    valued = VALUE_FLAGS.get(wrapper, ())
    letters = "".join(flag_letters(a, valued) for a in flags)
    if wrapper == "command":
        return "v" in letters or "V" in letters
    return wrapper == "sudo" and ("l" in letters or "--list" in flags)


def venv_command(seg, i):
    name = os.path.basename(seg[i].val)
    key = "uv" if name == "uvx" else name
    for word in RUN_IN_VENV[name] + ("",):
        k, _ = _arg_start(key, [t.val for t in seg[i + 1:]])
        i += 1 + k
        if word and (i >= len(seg) or seg[i].val != word):
            return None
    return i if i < len(seg) else None


def strip_prefix(seg, wraps=None):
    i, n, env = 0, len(seg), {}
    while i < n:
        v = seg[i].val
        m = ASSIGN.match(v)
        if m:
            env[m.group(1)] = m.group(2)
            i += 1
        elif v in SKIP_KW:
            i += 1
        elif os.path.basename(v) in WRAPPERS:
            w = os.path.basename(v)
            rest = [t.val for t in seg[i + 1:]]
            k, _ = _arg_start(w, rest, assigns=env if w == "env" else None)
            if only_looks_up(w, rest[:k]):
                return n, env
            if wraps is not None:
                wraps.append((w, i, i + 1 + k))
            i += 1 + k
            if w in WRAPPER_POSITIONAL and i < n and WRAPPER_POSITIONAL[w].match(seg[i].val):
                i += 1
        elif os.path.basename(v) in RUN_IN_VENV and venv_command(seg, i):
            i = venv_command(seg, i)
        else:
            break
    return i, env


def _in_real_search(path, cwd):
    parts = path.split("/")
    if "real-search" in parts[:-1]:
        return True
    return len(parts) == 1 and bool(cwd) and "real-search" in cwd.split("/")


def _takes_next(a, valued):
    if len(a) < 3 or a[0] != "-" or a[1] == "-":
        return False
    for j in range(1, len(a)):
        if "-" + a[j] in valued:
            return j == len(a) - 1
    return False


def _arg_start(name, args, words=(), assigns=None):
    key = "python" if PYTHON.match(name) else name
    valued = VALUE_FLAGS.get(key, ())
    inline_flags = INLINE_FLAGS.get(key, ())
    k, inline = 0, False
    while k < len(args):
        a = args[k]
        if a in valued:
            inline = inline or a in inline_flags
            k += 2
        elif key in CLUSTERED and _takes_next(a, valued):
            k += 2
        elif key == "yarn" and a == "workspace":
            k += 2
        elif key == "yarn" and a == "workspaces":
            k += 1
            if k < len(args) and args[k] == "foreach":
                k += 1
                valued = valued + FOREACH_VALUE_FLAGS
        elif key == "python" and len(a) > 2 and a[0] == "-" and a[1] != "-" and a[:2] in valued:
            inline = inline or a[:2] in inline_flags
            k += 1
        elif assigns is not None and ASSIGN.match(a):
            m = ASSIGN.match(a)
            assigns[m.group(1)] = m.group(2)
            k += 1
        elif a.startswith("-") or a in words:
            inline = inline or (key in NODES and a.startswith(("--eval=", "--print=")))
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
    return ("custom:%s" % rule["id"]) if rule is not None else ("builtin:%s" % kind)


class Hit(collections.namedtuple("Hit", "kind tool sub rule")):
    __slots__ = ()

    def gate_rule(self):
        return gate_rule_name(self.kind, self.rule)


SHELLS = ("sh", "bash", "zsh", "dash", "ksh")


def shell_c_text(name, args):
    k = shell_c_at(name, args)
    return None if k is None else args[k]


def shell_c_at(name, args):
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
    return k if has_c and k < len(args) else None


SHELL_VALUE_FLAGS = ("--rcfile", "--init-file")
SHELL_PRINT_ONLY = ("--help", "--version")


def option_word(a):
    return a.replace("-", "").replace("_", "").lower()


def shell_script(args):
    k = 0
    while k < len(args) and args[k][:1] in ("-", "+"):
        a = args[k]
        if a == "--":
            k += 1
            break
        if a.startswith("--"):
            if a in SHELL_PRINT_ONLY or option_word(a) == "noexec":
                return None
            k += 2 if a in SHELL_VALUE_FLAGS else 1
            continue
        valued = a.count("o") + a.count("O")
        if a[0] == "-" and ("c" in a or "s" in a or "n" in a or (valued and "noexec" in map(option_word, args[k + 1:k + 1 + valued]))):
            return None
        k += 1 + valued
    return k if k < len(args) else None


INFO_FLAGS = ("--help", "-h", "--version")
PASS_THROUGH = ("--", "-args")


def own_flags(args):
    for k, a in enumerate(args):
        if a in PASS_THROUGH:
            return args[:k]
    return args


STOP_AT_FLAG = ("make", "gmake", "ninja", "waf", "ctest", "swift", "cargo", "cmake", "go", "npm")
REDIRECT = re.compile(r"^(?:\d*|&)(?:>>|>&|<&|<<<|>|<)(.*)$")


def without_redirects(toks):
    out, skip = [], False
    for t in toks:
        m = REDIRECT.match(t.raw)
        if skip:
            skip = False
        elif m:
            skip = not m.group(1)
        else:
            out.append(t.val)
    return out


def stops_at_flag(name, args, cwd):
    if name in STOP_AT_FLAG:
        return True
    if PYTHON.match(name):
        k, inline = _arg_start(name, args)
        if inline or k >= len(args):
            return False
        base = os.path.basename(args[k])
        return base == "waf" or (base in ("render.py", "search.py") and _in_real_search(args[k], cwd))
    tool = _package_tool(name, args)[0]
    return tool in TSC_TOOLS or tool == "playwright"


def program_args(name, args):
    if name in SHELLS:
        k = shell_script(args)
        return [] if k is None else args[k + 1:]
    if PYTHON.match(name):
        k, inline = _arg_start(name, args)
        return args if inline else args[k + 1:]
    return _package_tool(name, args)[1]


def info_call(name, toks, cwd=""):
    args = without_redirects(toks)
    if not any(a in INFO_FLAGS for a in own_flags(args)):
        return False
    if stops_at_flag(name, args, cwd):
        return True
    rest = program_args(name, args)
    return bool(rest) and all(a in INFO_FLAGS for a in rest)


def command_text(seg):
    i, _ = strip_prefix(seg)
    if i >= len(seg):
        return None
    return shell_c_text(os.path.basename(seg[i].val), [t.val for t in seg[i + 1:]])


def classify(seg, i, cwd, rules, inside):
    vals = [t.val for t in seg[i:]]
    inner = shell_c_text(os.path.basename(vals[0]), vals[1:]) if vals else None
    if inner is not None:
        hits = inside[inner]
        return Hit(hits[0][1].kind, None, None, hits[0][1].rule) if hits else None
    if vals and info_call(os.path.basename(vals[0]), seg[i + 1:], cwd):
        if rules and custom_rule(os.path.basename(vals[0]), " ".join(vals), rules) is not None:
            door_error("door: help/version call passed ungated, skipping custom rule: %s" % " ".join(vals)[:200])
        return None
    hit = _classify_builtin(seg, i, cwd)
    if hit is None and rules:
        r = custom_rule(os.path.basename(vals[0]), " ".join(vals), rules) if vals else None
        if r is not None:
            return Hit("custom", i, i, r)
    return hit


PYTEST = ("pytest", "py.test")
PYTEST_LIGHT = ("-h", "--help", "--version", "--collect-only", "--co")
PYTEST_WORKERS = re.compile(r"^(-[vqsxl]*n|--numprocesses(?==|$))=?(.*)$")


def pytest_module(args):
    k = 0
    while k < len(args) and args[k].startswith("-"):
        if args[k] == "-m":
            return k + 2 if args[k + 1:k + 2] == ["pytest"] else None
        if args[k].startswith("-m"):
            return k + 1 if args[k] == "-mpytest" else None
        k += 2 if args[k] in VALUE_FLAGS["python"] else 1
    return None


def many_workers(args):
    if any(a in PYTEST_LIGHT for a in args):
        return False
    count = "1"
    for k, a in enumerate(args):
        m = PYTEST_WORKERS.match(a)
        if m:
            count = m.group(2) or "".join(args[k + 1:k + 2])
    return count not in ("", "0", "1")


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
    if name in SHELLS:
        k = shell_script(args)
        if k is not None and fnmatch.fnmatch(os.path.basename(args[k]), "build*.sh"):
            return _builtin("script", i + 1 + k, i + 1 + k)
    if name in PYTEST or PYTHON.match(name):
        k = 0 if name in PYTEST else pytest_module(args)
        if k is None or not many_workers(args[k:]):
            return None
        return _builtin("pytest", i + k, i + k)
    if name in ("make", "gmake"):
        return None if light_call(name, args) else _builtin("make", i, i)
    if name in ("ninja", "waf", "xcodebuild", "ctest"):
        return None if light_call(name, args) else _builtin(name, i, i)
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


DEFAULT_JOBS = 4
CLI_CALL = re.compile(r"""cpu-guard['"]? (?:enter|run)\b""")


VARIABLE = re.compile(r"^\$(?:\{([A-Za-z_]\w*|\d)\}|([A-Za-z_]\w*|\d))$")


def variable(written):
    m = VARIABLE.match(written or "")
    return m and (m.group(1) or m.group(2))


def jobs_text(written, lane_cores):
    if variable(written):
        return variable_at_most(variable(written), granted_or(int(lane_cores), lane_cores))
    if not (written and written.isdigit() and int(written)):
        return '"${CPU_GUARD_JOBS:-%s}"' % lane_cores
    n = int(written)
    return written if n == 1 else at_most(granted_or(n, lane_cores), n)


def granted_or(n, lane_cores):
    return "${CPU_GUARD_JOBS:-%d}" % min(n, int(lane_cores))


def at_most(granted, n):
    return '"$((%s<%d?%s:%d))"' % (granted, n, granted, n)


def variable_at_most(name, granted):
    typed = '"${%s:-}"' % name
    return '"$([ %s -gt 0 ] 2>/dev/null && [ %s -lt "%s" ] && echo %s || echo "%s")"' % (typed, typed, granted, typed, granted)


Piece = collections.namedtuple("Piece", "quote chars")


@functools.lru_cache(maxsize=4096)
def pieces_of(raw):
    scan = Scan(raw)
    out = []
    i, n = 0, len(raw)
    while i < n:
        if raw[i] == "'":
            j = raw.find("'", i + 1)
            j = n if j == -1 else j
            out.append(Piece("'", [Char(raw[p], p, p + 1, False, False) for p in range(i + 1, j)]))
            i = j + 1
        elif raw[i:i + 2] == "$'":
            chars, i = ansi_quoted(raw, i + 2, n)
            out.append(Piece("$'", chars))
        elif raw[i] == '"':
            chars, i = quoted_chars(scan, i + 1)
            out.append(Piece('"', chars))
        elif raw[i] == "\\":
            if raw[i + 1:i + 2] not in ("", "\n"):
                out.append(Piece("\\", [Char(raw[i + 1], i, i + 2, False, False)]))
            i += 2
        else:
            if not out or out[-1].quote:
                out.append(Piece("", []))
            found = scan.expansion_end(i, False, n) if raw[i] in "$`" else None
            end = found or i + 1
            out[-1].chars.extend(raw_chars(raw, i, end, scan.spans(i, end, False, n) if found else ()) if found or raw[i] in "$`*?[{~"
                                 else [Char(raw[i], i, end, False, False)])
            i = end
    return out


def for_the_inner_shell(quote, text, live):
    if quote == '"':
        text = re.sub(r'(["\\$`])', r"\\\1", text)
        return re.sub(r"\\(\$\{\w+:-\})", r"\1", text) if live else text
    return text if quote in ("'", "$'") and "'" not in text and not (quote == "$'" and "\\" in text) else None


def for_this_shell(quote, text, live):
    if quote == '"':
        return text[1:-1] if text[:1] == '"' else text
    return {"": text, "'": "'%s'" % text, "$'": "'%s$'" % text}.get(quote)


def respell(tok, edits, spell, keep=0):
    pieces = pieces_of(tok.raw)
    flat = [(c, k) for k, p in enumerate(pieces) for c in p.chars]
    if "".join(c.val for c, _ in flat) != tok.val:
        return None
    edits = outermost([e for e in edits if spell is for_this_shell or not any(c.run for c, _ in flat[e[0]:e[1]] or flat[max(0, e[0] - 1):e[0]])])
    out = []
    for a, b, text in edits:
        span = flat[a:b] if b > a else flat[a - 1:a] if a else flat[:1]
        if not span or len({k for _, k in span}) != 1:
            break
        text = spell(pieces[span[0][1]].quote, text, any(c.live for c, _ in span))
        if text is None:
            break
        first, last = span[0][0], span[-1][0]
        start, end = (first.start, last.end) if b > a else (first.end,) * 2 if a else (first.start,) * 2
        out.append((tok.start + start, tok.start + end, text))
    else:
        return out
    replaced = {p for a, b, _ in edits for p in range(a, b)}
    if any(c.live for p, (c, _) in enumerate(flat) if p not in replaced or spell is for_the_inner_shell):
        return None
    if spell is for_the_inner_shell:
        return [(tok.start, tok.end, shlex.quote(apply_edits(tok.val, edits)))]
    text, at = tok.val[:keep], keep
    for a, b, new in edits:
        text += (shlex.quote(tok.val[at:a]) if a > at else "") + new
        at = b
    return [(tok.start, tok.end, text + (shlex.quote(tok.val[at:]) if at < len(tok.val) else ""))]


def inner_edits(seg, cwd, lane_cores, rewritten):
    i, _ = strip_prefix(seg)
    if i >= len(seg):
        return []
    name = os.path.basename(seg[i].val)
    k = shell_c_at(name, [t.val for t in seg[i + 1:]])
    if k is None:
        return []
    tok = seg[i + 1 + k]
    moved = respell(tok, rewritten[tok.val, cwd], for_the_inner_shell)
    if moved is None:
        cli_module().log.warn("door: %s -c text cannot be rewritten safely; gated, but a job count inside it is not capped: %r" % (name, tok.val[:200]))
        return []
    return moved


COUNT_SETTINGS = ("JOBS", "CMAKE_BUILD_PARALLEL_LEVEL", "CTEST_PARALLEL_LEVEL", "CARGO_BUILD_JOBS")
FLAG_SETTINGS = ("MAKEFLAGS", "GNUMAKEFLAGS")
FLAG_COUNT = re.compile(r"(?:^[A-Za-z]*?j[ \t]*|(?:^|(?<=\s))-[A-Za-z]*?j[ \t]*|(?:^|(?<=\s))--jobs(?:=|[ \t]+|$))(\d+|\$\([^()]*\)|\$\{\w+\}|\$\w+|`[^`]*`|)(?=\s|$)")
EXPORTS = ("export", "declare", "typeset", "local", "readonly")


def typed_settings(seg, makes):
    i, _ = strip_prefix(seg)
    takes_all = i < len(seg) and (makes or seg[i].val in EXPORTS)
    for t in seg if takes_all else seg[:i]:
        m = ASSIGN.match(t.val)
        if m and m.group(1) in COUNT_SETTINGS + FLAG_SETTINGS:
            yield t, m


def setting_edits(seg, makes, lane_cores):
    edits = []
    for tok, m in typed_settings(seg, makes):
        at = m.start(2)
        if m.group(1) in FLAG_SETTINGS:
            spans = [(at + c.start(1), at + c.end(1), c.group(1)) for c in FLAG_COUNT.finditer(m.group(2))]
        else:
            spans = [(at, m.end(2), m.group(2))] if JVAL.match(m.group(2)) else []
        moved = respell(tok, [(a, b, jobs_text(written, lane_cores)) for a, b, written in spans], for_this_shell, keep=at)
        if moved is None:
            cli_module().log.warn("door: %s cannot be rewritten safely; gated, but its job count is not capped" % tok.raw[:200])
        edits.extend(moved or [])
    return edits


def outermost(edits):
    kept, reach = [], 0
    for e in sorted(edits, key=lambda e: (e[0], e[0] != e[1], -e[1])):
        if e[0] >= reach:
            kept.append(e)
            reach = e[1]
    return kept


def command_edits(segs, hits, cwd, lane_cores):
    top = (None, cwd)
    parsed = {top: (segs, hits)}
    order = [top]
    rules, known = None, ({}, {})
    for key in order:
        segs, hits = parsed[key]
        cwds = effective_cwds(segs, key[1])
        for si, hit, _ in hits:
            text = command_text(segs[si]) if hit.tool is None else None
            inner = (text, cwds[si])
            if text is not None and inner not in parsed:
                rules = read_rules(_rules_log) if rules is None else rules
                parsed[inner] = analyze(text, rules, known)
                order.append(inner)
    rewritten = {}
    for key in sorted(order[1:], key=lambda k: len(k[0])) + [top]:
        rewritten[key] = level_edits(parsed[key], key[1], lane_cores, rewritten)
    return rewritten[top]


def level_edits(parsed, cwd, lane_cores, rewritten):
    segs, hits = parsed
    edits = []
    cwds = effective_cwds(segs, cwd)
    makes = {si for si, hit, _ in hits if hit.kind == "make"}
    for si, hit, _ in hits:
        edits.extend(segs[si].outer(e) for e in build_edits(segs[si], hit, cwds[si], lane_cores, rewritten))
    for si, seg in enumerate(segs if hits else ()):
        edits.extend(seg.outer(e) for e in setting_edits(seg, si in makes, lane_cores))
    return outermost(edits)


def fit_argv(argv, env, cwd):
    cmd = shlex.join(argv)
    segs, hits = analyze(cmd, read_rules(_rules_log))
    if not hits:
        i, _ = strip_prefix(segs[0])
        if i >= len(segs[0]):
            return list(argv)
        hits = [(0, Hit("custom", i, i, None), {})]
    edits = command_edits(segs, hits, cwd, env["CPU_GUARD_JOBS"])
    if not edits:
        return list(argv)
    r = subprocess.run(["/bin/sh", "-c", "printf '%s\\0' " + apply_edits(cmd, edits)], env=env, capture_output=True, check=True)
    return [os.fsdecode(a) for a in r.stdout.split(b"\0")[:-1]]


NO_EDIT_KINDS = ("browser", "tsc")


def procs_flag(seg, at, end):
    valued = VALUE_FLAGS["xargs"]
    found = None
    k = at + 1
    while k < end:
        t = seg[k]
        a = t.val
        letters = flag_letters(a, valued)
        attached = None
        if a == "--max-procs" or letters.endswith("P") and len(letters) == len(a) - 1:
            if k + 1 < end:
                v = seg[k + 1]
                found = (v.start, v.end, "", v.val)
            k += 2
            continue
        if a.startswith("--max-procs="):
            attached = len("--max-procs=")
        elif letters.endswith("P"):
            attached = 1 + len(letters)
        if attached is not None:
            found = (t.start, t.end, a[:attached], a[attached:])
        k += 2 if a in valued or _takes_next(a, valued) else 1
    return found


def fan_out(seg, wraps, lane_cores):
    flags = []
    for name, at, end in wraps:
        if name == "xargs":
            flag = procs_flag(seg, at, end)
            if flag:
                flags.append((flag, end))
    if not flags:
        return None, [], None
    (start, stop, prefix, value), utility = flags[0]
    if len(flags) > 1 or not value.isdigit():
        cli_module().log.warn("door: xargs %s: gated without a rewrite, so its parallel jobs are not capped" % (
            "inside xargs" if len(flags) > 1 else "-P %r is not a plain number" % value[:40]))
        return None
    n = int(value)
    if n == 1:
        return None, [], None
    if n == 0:
        procs, each = jobs_text(None, lane_cores), "1"
    else:
        granted = granted_or(n, lane_cores)
        fewer = "%s<%d?%s:%d" % (granted, n, granted, n)
        procs, each = '"$((%s))"' % fewer, '"$((%s/(%s)))"' % (granted, fewer)
    return each, [(start, stop, prefix + procs)], utility


def cap_words(jobs):
    return "".join("${CPU_GUARD_JOBS:+%s=%s} " % pair for pair in cli_module().slots.caps_env(jobs))


def build_edits(seg, hit, cwd, lane_cores, rewritten):
    wraps = []
    strip_prefix(seg, wraps)
    fanned = fan_out(seg, wraps, lane_cores)
    if fanned is None:
        return []
    each, edits, utility = fanned
    jobs = each or jobs_text(None, lane_cores)
    if hit.tool is None:
        edits.extend(inner_edits(seg, cwd, lane_cores, rewritten))
    if hit.kind in NO_EDIT_KINDS:
        return edits
    stripped = [(name, end) for name, at, end in wraps if end < len(seg) and (
        name == "sudo" or name == "env" and any(t.val in ("-", "-i", "--ignore-environment") for t in seg[at + 1:end]))]
    if utility is not None and utility < len(seg):
        edits.append((seg[utility].start, seg[utility].start, "env " + cap_words(jobs)))
    for name, end in stripped:
        at = end - 1 if name == "sudo" and seg[end - 1].val == "--" else end
        edits.append((seg[at].start, seg[at].start, cap_words(jobs)))
    if hit.tool is None:
        return edits
    return edits + jobs_edits(seg, hit, cwd, each, lane_cores, bool(stripped) or utility is not None)


def after_own_args(seg, tool):
    last = tool
    for k in range(tool + 1, len(seg)):
        if seg[k].val == "--" or REDIRECT.match(seg[k].raw):
            break
        last = k
    return None if seg[last].val == "--build" else seg[last].end


J_IN_CLUSTER = {"make", "gmake", "ninja", "waf", "cargo"}
VALUED_BEFORE_J = {"make": "CfIlOoWE", "ninja": "Cfkldtw", "waf": "ozbtfp", "cargo": "pFZC"}
BARE_JOBS = {"make": ("--jo", "--job", "--jobs"), "cmake": ("--parallel",), "ctest": ("--parallel",)}
JOB_WORDS = ("--jo", "--job", "--jobs", "-jobs", "--parallel")
ENDS_OPTIONS = ("make", "cargo", "swift", "go")
NEGATIVE = re.compile(r"^(-\d+|default)$")
WORKER_FLAGS = {"pytest": ("-n", "--numprocesses", "--maxprocesses"), "swift": ("--num-workers",),
                "xcodebuild": ("-parallel-testing-worker-count", "-maximum-parallel-testing-workers",
                               "-maximum-concurrent-test-simulator-destinations", "-maximum-concurrent-test-device-destinations")}


def split_j(v, kind):
    if v[:1] != "-":
        return None
    valued = VALUED_BEFORE_J.get(kind)
    at = 1
    if valued is not None and v[1:2] != "-":
        while at < len(v) and v[at] != "j" and v[at].isalpha() and v[at] not in valued:
            at += 1
    if v[at:at + 1] != "j":
        return None
    head, rest = v[:at + 1], v[at + 1:]
    if kind == "cargo" and rest[:1] == "=":
        head, rest = head + "=", rest[1:]
    return head, rest


def is_count(v, kind):
    if kind == "custom":
        return v.isdigit()
    return bool(kind == "pytest" and v in ("auto", "logical") or JVAL.match(v) or kind == "cargo" and NEGATIVE.match(v))


def jobs_edits(seg, hit, cwd, each, lane_cores, bare):
    def jobs(written=None):
        if not each:
            return jobs_text(written, lane_cores)
        if variable(written):
            return variable_at_most(variable(written), each.strip('"'))
        if not (written and written.isdigit() and int(written)):
            return each
        n = int(written)
        return "1" if n == 1 or each == "1" else at_most(each[1:-1], n)

    kind, tool, sub = hit.kind, hit.tool, hit.sub
    edits = []
    grants = cli_module().grants
    inject = grants.grant_flags(kind, grants.version_of(kind, seg[tool].val, cwd), jobs(), bare)
    if kind == "ninja" and not inject:
        inject = ('$([ -n "$CPU_GUARD_JOBSERVER" ] || echo -j%s)' % jobs(),)
    found = False
    native = kind
    k = tool + 1
    while k < len(seg):
        v = seg[k].val
        nxt = seg[k + 1] if k + 1 < len(seg) else None
        counted = nxt is not None and is_count(nxt.val, native)
        short = split_j(v, native)
        go_p = native == "go" and re.match(r"^-p(=.*)?$", v)
        flag, eq, written = v.partition("=")
        if v == "--" and native == "cmake":
            native = "make"
        elif v == "--" and native in ENDS_OPTIONS or v == "-args" and native == "go":
            break
        elif native == "pytest" and PYTEST_WORKERS.match(v) and v not in WORKER_FLAGS["pytest"]:
            m = PYTEST_WORKERS.match(v)
            if m.group(2):
                edits.append((seg[k].start, seg[k].end, v[:m.start(2)] + jobs(m.group(2))))
            elif counted:
                edits.append((seg[k].start, nxt.end, v + " " + jobs(nxt.val)))
                k += 1
        elif flag in WORKER_FLAGS.get(native, ()):
            if eq:
                edits.append((seg[k].start, seg[k].end, flag + "=" + jobs(written)))
            elif counted:
                edits.append((seg[k].start, nxt.end, v + " " + jobs(nxt.val)))
                k += 1
        elif short and short[1] and is_count(short[1], native):
            edits.append((seg[k].start, seg[k].end, short[0] + jobs(short[1])))
            found = True
        elif short and not short[1]:
            if counted:
                edits.append((seg[k].start, nxt.end, short[0] + " " + jobs(nxt.val)))
                k += 1
            elif native != "custom":
                edits.append((seg[k].start, seg[k].end, short[0] + " " + jobs()))
            found = True
        elif go_p:
            found = True
            if eq:
                edits.append((seg[k].start, seg[k].end, "-p=" + jobs(written)))
            elif counted:
                edits.append((seg[k].start, nxt.end, "-p " + jobs(nxt.val)))
                k += 1
        elif v in JOB_WORDS and counted:
            edits.append((seg[k].start, nxt.end, v + " " + jobs(nxt.val)))
            found = True
            k += 1
        elif v in BARE_JOBS.get(native, ()):
            edits.append((seg[k].start, seg[k].end, v + " " + jobs()))
            found = True
        elif eq and flag in JOB_WORDS and (native != "custom" or is_count(written, native)):
            edits.append((seg[k].start, seg[k].end, flag + "=" + jobs(written)))
            found = True
        k += 1
    if not found and inject:
        words = " ".join(inject)
        at = after_own_args(seg, tool) if kind == "cmake" else seg[sub].end
        if at is not None:
            edits.append((at, at, " " + words))
    return edits


def apply_edits(cmd, edits):
    out, at = [], 0
    for a, b, text in sorted(edits, key=lambda e: (e[0], e[1])):
        out.extend((cmd[at:a], text))
        at = b
    return "".join(out) + cmd[at:]


def follow_cd(seg, cwd):
    i, _ = strip_prefix(seg)
    if seg.nested or not (i + 1 < len(seg) and seg[i].val in ("cd", "pushd")):
        return cwd
    t = os.path.expandvars(os.path.expanduser(seg[i + 1].val))
    if t.startswith("-") or re.search(r"[$`*?]", t):
        return cwd
    return os.path.normpath(t if os.path.isabs(t) else os.path.join(cwd, t))


def effective_cwds(segs, cwd):
    exists = functools.lru_cache(maxsize=None)(os.path.isdir)
    out, at = [], cwd
    for seg in segs:
        out.append(at if exists(at) else cwd)
        at = follow_cd(seg, at)
    return out


def effective_cwd(segs, upto, cwd):
    return effective_cwds(segs[:upto + 1], cwd)[upto]


def analyze(cmd, rules=None, known=None):
    parsed, inside = ({}, {}) if known is None else known
    order, seen = [cmd], {cmd}
    for text in order:
        if text not in parsed:
            parsed[text] = tokenize(text)
        for seg in parsed[text]:
            inner = command_text(seg)
            if inner is not None and inner not in inside and inner not in seen:
                seen.add(inner)
                order.append(inner)
    for text in sorted(order, key=len):
        if text not in inside:
            inside[text] = level_hits(parsed[text], rules, inside)
    return parsed[cmd], inside[cmd]


def level_hits(segs, rules, inside):
    hits = []
    cwd = ""
    for si, seg in enumerate(segs):
        i, env = strip_prefix(seg)
        if i < len(seg):
            c = classify(seg, i, cwd, rules, inside)
            if c:
                hits.append((si, c, env))
        cwd = follow_cd(seg, cwd)
    return hits


CLI_LAYOUTS = (os.path.join("..", "scripts", "cpu-guard"),
               os.path.join("..", "bin", "cpu-guard"))
_CLI = []


def cli_path():
    for rel in CLI_LAYOUTS:
        c = os.path.join(HERE, rel)
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


_ENTRY = []
_SAVIOR = []


def entry_module():
    if not _ENTRY:
        path = cli_path()
        if path is None:
            raise RuntimeError("cpu-guard CLI not found beside the hook (looked for %s)" % ", ".join(CLI_LAYOUTS))
        loader = importlib.machinery.SourceFileLoader("cpu_guard_cli", path)
        spec = importlib.util.spec_from_loader("cpu_guard_cli", loader)
        entry = importlib.util.module_from_spec(spec)
        loader.exec_module(entry)
        _ENTRY.append(entry)
    return _ENTRY[0]


def savior_module():
    if not _SAVIOR:
        _SAVIOR.append(entry_module().attach(lite=True))
    return _SAVIOR[0]


def cli_module():
    if not _CLI:
        _CLI.append(entry_module().attach())
    return _CLI[0]


def emergency_log(msg):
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


def gated_command(cli_file, lane, sizes, who, label, rewritten):
    enter = "%s enter --holder $$ --lane %s %s--who %s --label %s" % (display_path(cli_file), shlex.quote(lane), sizes, shlex.quote(who), shlex.quote(label))
    return '__cg=$(%s); __cgrc=$?; case "$__cgrc" in 129|130|137|143) (exit "$__cgrc");; *) eval "$__cg";; esac && %s' % (enter, rewritten)


def size_flags(line, kind):
    out = ""
    if line:
        out += "--cores %d " % line["place"]["needs"]
        mem = line["place"]["mem_needs"]
        if cli_module().store.is_number(mem) and mem > 0:
            out += "--mem %g " % max(0.1, round(mem, 1))
    if kind:
        out += "--kind %s " % shlex.quote(kind)
    return out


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
    if CLI_CALL.search(cmd):
        return None
    segs, hits = analyze(cmd, read_rules(_rules_log))
    if not hits:
        return None

    try:
        if not savior_module().present():
            return None
        cli = cli_module()

        session_cwd = data.get("cwd") or os.getcwd()
        si, hit, env = hits[0]
        cwd = effective_cwd(segs, si, session_cwd)
        lane = cli.lanes.resolve_lane(env.get("CPU_GUARD_LANE"), cwd)
        who = str(data.get("session_id") or "")[:8]
        label = (ti.get("description") or "").strip()
        if not label:
            seg = segs[si]
            label = seg.written(cmd)
        label = cli.lanes.clean_label(label)

        try:
            line = cli.admission.preview(lane, hit.kind)
        except Exception as e:
            door_error("door: could not read the line (%s: %s); gated anyway (enter, the one writer, sorts the files out)" % (type(e).__name__, e))
            line = None

        lane_cores = line["place"]["needs"] if line else DEFAULT_JOBS
        rewritten = apply_edits(cmd, command_edits(segs, hits, session_cwd, lane_cores))

        sizes = size_flags(line, hit.kind)
        try:
            to_peer = cli.offload.door_wants_run(lane, cmd, session_cwd)
        except Exception as e:
            door_error("door: could not check the linked Mac (%s: %s); gated for this Mac" % (type(e).__name__, e))
            to_peer = False
        if to_peer:
            gated = '%s run --lane %s %s--who %s --label %s -- /bin/sh -c %s' % (
                display_path(cli_path()), shlex.quote(lane), sizes, shlex.quote(who), shlex.quote(label), shlex.quote(rewritten))
        else:
            gated = gated_command(cli_path(), lane, sizes, who, label, rewritten)
        reason = ("CPU Savior: heavy command, so it waits its turn in line (lane %s). It goes in when the Mac has its cores free%s. "
                  "Send exactly this instead%s:\n%s" % (lane, "; it may run on Sofia if this Mac is still full in 15 s" if to_peer else "",
                                                       " (change --cores N or --mem GB if the job needs another size)" if line else "", gated))
        if line is None:
            ctx = ("The line could not be read just now (logged). You are not in line until you send the gated command. "
                   "Use run_in_background: true; do not retry it once sent.")
        else:
            place = line["place"]
            ctx = "%s; %d running. You are not in line until you send the gated command; once sent, do not retry it." % (
                cli.say.place_text(place, "you'll be"), line["running"])
            if line["beside"]:
                ctx += " You may start sooner beside the line (backfill) when your turn is checked."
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
    except BaseException as e:
        signal.alarm(0)
        door_error("door: %s: %s; command passes ungated" % (type(e).__name__, e))
        out = None
    if out is not None:
        answer(json.dumps(out) + "\n")
    return 0


def answer(text):
    try:
        if sys.stdout is None:
            raise OSError("stdout is closed")
        data = text.encode("utf-8", "replace")
        while data:
            data = data[os.write(1, data):]
    except OSError as e:
        door_error("door: the answer could not be written (%s: %s); command passes ungated" % (type(e).__name__, e))


if __name__ == "__main__":
    sys.exit(main())
