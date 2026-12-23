import json
import os
import shlex
import subprocess

import helpers

FAKE_SSH = r'''#!/usr/bin/env python3
import os, signal, subprocess, sys, time
OUTPUT_ENDS_S = 1.0
args = sys.argv[1:]
i = 0
while i < len(args) and args[i] == "-o":
    i += 2
host, cmd = args[i], " ".join(args[i + 1:])
home = os.environ["FAKE_REMOTE_HOME"]
if os.path.exists(os.path.join(home, "unreachable")):
    sys.stderr.write("ssh: connect to host %s port 22: Operation timed out\n" % host)
    sys.exit(255)
env = dict(os.environ, HOME=home, PATH=os.path.join(home, "fakebin") + os.pathsep + os.environ["PATH"])
if os.path.exists(os.path.join(home, "hang")):
    time.sleep(20)
    sys.exit(255)
stdin_data = sys.stdin.buffer.read()
PATH_AS_SENT, FAKES_FIRST = "PATH=/usr/local/bin:", 'PATH="$HOME/fakebin":/usr/local/bin:'
cmd = cmd.replace(PATH_AS_SENT, FAKES_FIRST)
stdin_data = stdin_data.replace(PATH_AS_SENT.encode(), FAKES_FIRST.encode())
running = "run --lane" in cmd
if running and os.path.exists(os.path.join(home, "no-perl")):
    cmd = cmd.replace("/usr/bin/perl", "/nonexistent/perl")
child = subprocess.Popen(["/bin/sh", "-c", cmd], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL if os.path.exists(os.path.join(home, "cut-early")) else None, start_new_session=True,
                         preexec_fn=lambda: signal.alarm(240))
def forward(signum, frame):
    open(os.path.join(home, "ssh-signalled"), "w").close()
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except Exception:
        pass
    os._exit(255)
child.stdin.write(stdin_data)
child.stdin.close()
for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(s, forward)
import re
found = re.search(r"__CPU_SAVIOR_RC_([0-9a-f]+)=", cmd) or re.search(r'my \$nonce = "([0-9a-f]+)"', stdin_data.decode("utf-8", "replace"))
real = ("__CPU_SAVIOR_RC_" + found.group(1)).encode() if found else None
drop = os.path.exists(os.path.join(home, "drop-sentinel")) and running
cut = os.path.exists(os.path.join(home, "drop-connection")) and running
dies = os.path.exists(os.path.join(home, "ssh-dies")) and running
early = os.path.exists(os.path.join(home, "cut-early")) and running
if os.path.exists(os.path.join(home, "drop-everything")) and running:
    child.stdout.read()
    child.wait()
    sys.exit(int(open(os.path.join(home, "drop-everything")).read()))
pattern = re.compile(real + rb"=\d+\n") if real else None
fd = child.stdout.fileno()
import select
ended = None
while True:
    if ended is None and child.poll() is not None:
        ended = time.time()
    if not select.select([fd], [], [], 0.1)[0]:
        if ended is None or time.time() - ended < OUTPUT_ENDS_S:
            continue
        break
    if ended is not None and time.time() - ended >= OUTPUT_ENDS_S:
        break
    chunk = os.read(fd, 65536)
    if not chunk:
        break
    if (drop or cut) and pattern:
        chunk = pattern.sub(b"", chunk)
    try:
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        os._exit(255)
    if early and b"go\n" in chunk:
        os._exit(255)
child.wait()
sys.exit(255 if cut or dies else 0)
'''

FAKE_RSYNC = r'''#!/usr/bin/env python3
import os, shutil, sys, time
args = sys.argv[1:]
home = os.environ["FAKE_REMOTE_HOME"]
if "--version" in args:
    sys.exit(0)
if os.path.exists(os.path.join(home, "rsync-slow")):
    time.sleep(3)
if os.path.exists(os.path.join(home, "rsync-fails")):
    sys.stderr.write("rsync: connection unexpectedly closed\n")
    sys.exit(23)
positional = []
i = 0
while i < len(args):
    if args[i] == "-e":
        i += 2
        continue
    if not args[i].startswith("-"):
        positional.append(args[i])
    i += 1
def where(p):
    if ":" in p and not p.startswith("/"):
        return os.path.join(home, p.split(":", 1)[1].replace("\\ ", " "))
    return p
src, dest = where(positional[0]), where(positional[1])
names = [n for n in sys.stdin.buffer.read().split(b"\0") if n]
if ":" in positional[0] and os.path.exists(os.path.join(home, "rsync-slow-back")):
    open(os.path.join(home, "rsync-back-started"), "w").close()
    time.sleep(20)
for n in names:
    n = n.decode()
    if n.startswith("sub/") and os.path.exists(os.path.join(home, "rsync-skips-sub")):
        continue
    target = os.path.join(dest, n)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    source = os.path.join(src, n)
    if os.path.islink(source) and "-L" not in args:
        os.symlink(os.readlink(source), target)
    else:
        shutil.copy2(source, target)
'''

FAKE_TRASH = r'''#!/bin/sh
[ -e "$HOME/trash-fails" ] && { echo "trash: permission denied" >&2; exit 1; }
[ -e "$HOME/job-running" ] && { [ -e "$HOME/job-exited" ] && echo after || echo before; } >> "$HOME/trash-order"
mkdir -p "$HOME/.Trash"
for p in "$@"; do mv "$p" "$HOME/.Trash/$(date +%s)-$(basename "$p")"; done
'''


FAKE_DF = "#!/bin/sh\necho '/dev/disk1s1 2000000000 1000 900000000 1% 1 1 1% /'\n"


def write_exec(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        first, rest = text.split("\n", 1)
        stop = 'import os\nif os.environ.get("FAKE_WARM"):\n    raise SystemExit(0)' if "python" in first else '[ -n "$FAKE_WARM" ] && exit 0'
        f.write("%s\n%s\n%s" % (first, stop, rest))
    os.chmod(path, 0o755)
    subprocess.run([path], env=dict(os.environ, FAKE_WARM="1"), check=True, capture_output=True, timeout=60)


def build_peer(root, peer_env, py=None, cli=None):
    rhome = os.path.join(root, "rhome")
    write_exec(os.path.join(root, "fake-ssh"), FAKE_SSH)
    write_exec(os.path.join(root, "fake-rsync"), FAKE_RSYNC)
    write_exec(os.path.join(rhome, "fakebin", "trash"), FAKE_TRASH)
    write_exec(os.path.join(rhome, "fakebin", "df"), FAKE_DF)
    guard_home = os.path.join(root, "peer-guard-home")
    exports = "".join("export %s=%s\n" % (k, shlex.quote(v)) for k, v in sorted(peer_env.items()))
    write_exec(os.path.join(rhome, ".claude", "scripts", "cpu-guard"),
               "#!/bin/sh\nexport CPU_GUARD_HOME=%s\nexport CPU_GUARD_POLL=0.2\n%sexec %s %s \"$@\"\n" % (shlex.quote(guard_home), exports, shlex.quote(py or helpers.PY), shlex.quote(cli or helpers.CLI)))
    return {"CPU_GUARD_SSH": os.path.join(root, "fake-ssh"), "CPU_GUARD_RSYNC": os.path.join(root, "fake-rsync"), "FAKE_REMOTE_HOME": rhome}, rhome, guard_home


def make_repo(path, files):
    os.makedirs(path, exist_ok=True)
    for name, text in files.items():
        full = os.path.join(path, name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
    subprocess.run(["/usr/bin/git", "init", "-q", path], check=True)
    subprocess.run(["/usr/bin/git", "-C", path, "add", "-A"], check=True)
    subprocess.run(["/usr/bin/git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"], check=True)


class PeerCase(helpers.GuardCase):
    peer_env = {"CPU_GUARD_FAKE_CPU": "0,0,100", "CPU_GUARD_FAKE_LOAD": "0", "CPU_GUARD_FAKE_MEMORY": "1", "CPU_GUARD_FAKE_MEM_AVAIL": "20"}

    def setUp(self):
        helpers.GuardCase.setUp(self)
        import tempfile
        self.peer_root = os.path.realpath(tempfile.mkdtemp(prefix="peer-", dir=self.peer_parent()))
        extra, self.rhome, self.peer_home = build_peer(self.peer_root, self.peer_env, **self.peer_build())
        self.env.update(extra)
        self.env["CPU_GUARD_OFFLOAD_AFTER"] = "0"
        self.env["CPU_GUARD_CLEANUP_GRACE"] = "0"
        self.repo = self.repo_path()
        make_repo(self.repo, self.repo_files())
        self.ok("link", "add", "sofia", "--host", "fakehost")
        self.ok("pool", "set", "1")
        self.ok("pool", "set-ceiling", "1.0")

    def peer_parent(self):
        return helpers.TMPROOT

    def peer_build(self):
        return {}

    def repo_path(self):
        return os.path.join(self.work, "repo")

    def tearDown(self):
        import shutil
        for hog in getattr(self, "hogs", []):
            self.free(hog)
        for p in self.procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except Exception:
                    pass
        shutil.rmtree(self.peer_root, ignore_errors=True)
        helpers.GuardCase.tearDown(self)

    def repo_files(self):
        return {"Makefile": "check:\n\t@echo hello from $$(pwd)\n\t@mkdir -p out && echo report > out/report.txt && echo noise > out/other.txt && echo l > out/a.log\n"}

    def ok(self, *args, **kw):
        r = self.cli(*args, **kw)
        self.assertEqual(r.returncode, 0, "%s: %s %s" % (args, r.stdout, r.stderr))
        return r

    def hog(self):
        p = self.popen_cli("run", "--sofia", "no", "--cores", "1", "--lane", "hog", "--", "sleep", "600", cwd=self.work)
        self.hogs = getattr(self, "hogs", []) + [p]
        self.wait_until(lambda: [r for r in self.status()["running"] if r["lane"] == "hog"], timeout=60)
        return p

    def free(self, hog):
        if hog.poll() is None:
            hog.terminate()
            hog.wait(timeout=30)
        self.wait_until(lambda: not [r for r in self.status()["running"] if r["lane"] == "hog"], timeout=60)

    def queued_to_stay(self):
        try:
            with open(os.path.join(self.home, "state.json")) as f:
                return [q for q in json.load(f)["queue"] if q["lane"] == "repo" and q.get("route") == "local"]
        except FileNotFoundError:
            return []

    def job_after_the_hog(self, *extra, hog=None, until=None, cmd=("make", "check"), cwd=None, env=None):
        hog = hog or self.hog()
        p = self.popen_cli("run", "--cores", "1", "--lane", "repo", *(list(extra) + ["--"] + list(cmd)), cwd=cwd or self.repo, env=env or {})
        self.wait_until(until or self.queued_to_stay, timeout=90)
        self.free(hog)
        out, err = p.communicate(timeout=120)
        return subprocess.CompletedProcess(p.args, p.returncode, out, err)

    def job(self, *extra, **kw):
        return self.cli("run", "--cores", "1", "--lane", "repo", *(list(extra) + ["--", "make", "check"]), cwd=self.repo, **kw)

    def remote_temp(self):
        folder = os.path.join(self.rhome, "Downloads", "CPU Savior")
        return os.listdir(folder) if os.path.isdir(folder) else []
