import collections
import fnmatch
import os
import re
import shlex

from cpuguard import errors, knobs, transport, tree


Job = collections.namedtuple("Job", "kind tool root rel names bytes needs_swift")

TESTS = {
    ("swift", "test"), ("cargo", "test"), ("go", "test"), ("ctest", None), ("pytest", None), ("py.test", None),
}
BUILDS = {("swift", "build"), ("cargo", "build"), ("go", "build"), ("ninja", None), ("cmake", "--build")}
MAKES = ("make", "gmake")
MAKE_TESTS = ("check", "test", "tests")
PYTHONS = re.compile(r"^python[0-9.]*$")
NEVER_TOOLS = {"xcodebuild": "Xcode jobs stay here (Sofia has Xcode 14.2)", "xcrun": "Xcode jobs stay here (Sofia has Xcode 14.2)",
               "codesign": "signing stays here", "notarytool": "notarizing stays here", "altool": "notarizing stays here",
               "productsign": "signing stays here", "productbuild": "installer building stays here", "pkgbuild": "installer building stays here",
               "playwright": "browser jobs stay here", "puppeteer": "browser jobs stay here", "simctl": "simulators stay here"}
PIPE_TAILS = ("tail", "head", "grep", "tee")
SYSTEM_BINS = ("/bin/", "/usr/bin/", "/usr/local/bin/", "/opt/homebrew/bin/")
TOOLS_VERSION = re.compile(r"swift-tools-version:?\s*([0-9]+(?:\.[0-9]+){0,2})")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
MODE_RANK = {"off": 0, "tests": 1, "all": 2}
GLOB = re.compile(r"^[A-Za-z0-9._/*?\[\]+@%=,:-]+$")


def reaches_up(part):
    return part.startswith(".") and part != "." and fnmatch.fnmatchcase("..", part)


def check_returns(paths):
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise errors.GuardError("offload_return %r: a list of paths" % (paths,))
    for p in paths:
        if not GLOB.match(p) or p.startswith("/") or any(reaches_up(part) for part in p.split("/")):
            raise errors.GuardError("--return %r: a relative path or glob inside the repo, no spaces" % p)
    return list(paths)


def command_tokens(argv):
    if len(argv) == 3 and os.path.basename(argv[0]) in ("sh", "bash", "zsh") and argv[1] == "-c":
        lex = shlex.shlex(argv[2].replace("2>&1", " "), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex)
    return list(argv)


def split_segments(tokens):
    segments = [[]]
    ops = []
    for t in tokens:
        if t and set(t) <= set("&|;<>()"):
            ops.append(t)
            segments.append([])
        else:
            segments[-1].append(t)
    return segments, ops


def main_segment(tokens):
    segments, ops = split_segments(tokens)
    if any(not s for s in segments):
        return None, "the command is not a simple one"
    main = None
    for i, seg in enumerate(segments):
        last_op = ops[i - 1] if i else None
        if seg[0] == "cd" and len(seg) == 2 and (i == len(segments) - 1 or ops[i] == "&&") and last_op in (None, "&&") and main is None:
            continue
        if main is None and last_op in (None, "&&"):
            main = seg
            continue
        if main is not None and last_op == "|" and os.path.basename(seg[0]) in PIPE_TAILS:
            continue
        return None, "the command is not a simple one"
    if main is None:
        return None, "the command is not a simple one"
    return main, None


def words_of(main):
    words = list(main)
    while words and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]) or words[0] == "time"):
        words.pop(0)
    return words


def absolute_paths(tokens):
    for token in tokens:
        t = ASSIGNMENT.sub("", token)
        if t.startswith("~") or (t.startswith("/") and not t.startswith(SYSTEM_BINS)):
            return token
    return None


def path_of_token(token):
    if not token.startswith("-"):
        return ASSIGNMENT.sub("", token)
    if "=" in token:
        return token.split("=", 1)[1]
    return token[2:]


def outside(root, path):
    real = os.path.realpath(path)
    return real != root and not real.startswith(root + os.sep)


def leaving_path(tokens, root, cwd):
    segments, _ = split_segments(tokens)
    here = cwd
    for seg in segments:
        words = words_of(seg)
        if len(words) == 2 and words[0] == "cd":
            target = os.path.join(here, words[1])
            if words[1] == "-" or "$" in words[1] or "`" in words[1] or outside(root, target):
                return words[1]
            here = os.path.normpath(target)
            continue
        at = here
        for i, token in enumerate(seg):
            path = path_of_token(token)
            folder = (i and seg[i - 1] in ("-C", "--directory")) or (token.startswith("-C") and len(token) > 2) or token.startswith("--directory=")
            if not folder and ".." not in path.split("/"):
                continue
            target = os.path.join(at, path)
            if "$" in path or "`" in path or outside(root, target):
                return token
            if folder:
                if os.path.isabs(path):
                    return token
                at = os.path.normpath(target)
    return None


def classify(words):
    name = os.path.basename(words[0])
    sub = next((w for w in words[1:] if not w.startswith("-")), None)
    if name in NEVER_TOOLS:
        return None, NEVER_TOOLS[name]
    if "-arch" in words or any("arm64" in w for w in words):
        return None, "arm64 jobs stay here (Sofia is Intel)"
    if (name, sub) in TESTS or (name, None) in TESTS:
        return "tests", None
    if name in MAKES:
        return ("tests" if any(w in MAKE_TESTS for w in words[1:]) else "build"), None
    if PYTHONS.match(name):
        if words[1:3] in (["-m", "pytest"], ["-m", "unittest"]):
            return "tests", None
        return None, "not a test or build command Sofia can run"
    if (name, sub) in BUILDS or (name, None) in BUILDS:
        return "build", None
    return None, "not a test or build command Sofia can run"


def tools_version(root, cwd):
    for d in (cwd, root):
        path = os.path.join(d, "Package.swift")
        if os.path.isfile(path):
            with open(path, errors="replace") as f:
                m = TOOLS_VERSION.search(f.readline() + f.readline())
            return tuple(int(x) for x in m.group(1).split(".")) if m else None
    return None


def version_tuple(text):
    return tuple(int(x) for x in re.findall(r"[0-9]+", text or "")[:3])


def job_reason(config, lane, argv, cwd, link_offer="all"):
    mode = config.get("lanes", {}).get(lane, {}).get("offload", "tests")
    if mode == "off":
        return None, "lane %s: offload is off" % lane
    tokens = command_tokens(argv)
    main, why = main_segment(tokens)
    if why:
        return None, why
    words = words_of(main)
    if not words:
        return None, "the command is not a simple one"
    kind, why = classify(words)
    if why:
        return None, why
    if MODE_RANK["tests" if kind == "tests" else "all"] > min(MODE_RANK[mode], MODE_RANK[link_offer]):
        return None, "builds stay here (offload is tests)"
    root = tree.root_of(cwd)
    if root is None:
        return None, "not inside a git work tree"
    far = absolute_paths(tokens)
    if far:
        return None, "the command names %s, a path Sofia does not have" % far
    here = os.path.realpath(cwd)
    far = leaving_path(tokens, root, here)
    if far:
        return None, "the command names %s, which leaves the repo; Sofia would not have it" % far
    try:
        transport.rsync_bin()
    except errors.GuardError as e:
        return None, str(e)
    names = tree.files(root)
    inner = tree.nested(root, names)
    if inner:
        return None, "%s is a submodule or nested repo; Sofia would get it empty" % inner[0]
    rel = os.path.relpath(here, root)
    if rel != "." and (tree.ignored(root, rel) or not any(n.startswith(rel + "/") for n in names)):
        return None, "%s is ignored by git or holds nothing git sends; Sofia would not have it" % rel
    size = tree.size_bytes(root, names)
    if size > knobs.OFFLOAD_MAX_MB * 1024 * 1024:
        return None, "repo is %d MB, over the %d MB limit" % (size // (1024 * 1024), knobs.OFFLOAD_MAX_MB)
    needs = tools_version(root, os.path.realpath(cwd)) if os.path.basename(words[0]) == "swift" else None
    return Job(kind=kind, tool=os.path.basename(words[0]), root=root, rel=rel, names=names, bytes=size, needs_swift=needs), None


def peer_reason(job, peer):
    name = peer["name"]
    if not peer.get("reachable"):
        return peer.get("unusable") or "%s is unreachable" % name
    if peer.get("unusable"):
        return peer["unusable"]
    if job.needs_swift is not None:
        have = version_tuple(peer.get("swift"))
        if not have or job.needs_swift > have:
            return "Package needs Swift %s; %s has %s" % (".".join(str(x) for x in job.needs_swift), name, peer.get("swift") or "none")
    need_gb = 2.0 * job.bytes / float(1 << 30) + knobs.PEER_DISK_MARGIN_GB
    free = peer.get("disk_free_gb")
    if free is None or free < need_gb:
        return "%s has %s GB free, needs %.1f" % (name, "?" if free is None else "%.1f" % free, need_gb)
    return None
