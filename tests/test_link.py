import itertools
import json
import os
import shlex
import shutil
import tempfile
import unittest

import helpers
from fakepeer import make_repo
from helpers import GuardCase, ROOT, validate

cg = helpers.load_cli_module()

VM = """Mach Virtual Memory Statistics: (page size of 4096 bytes)
Pages free:                               1000.
Pages active:                             5000.
Pages inactive:                           2000.
Pages speculative:                         500.
Pages purgeable:                           250.
"""


def peer(**more):
    base = {"name": "sofia", "host": "h", "reachable": True, "unusable": None, "arch": "x86_64", "os": "12.7", "swift": "5.7.2", "version": "0.1.9",
            "logical_cpus": 24, "pool": 22, "cores_free": 17.0, "cores_busy": 6.0, "cores_in_use": 0, "cores_starting": 0, "running": 0, "waiting": 0, "marks": [],
            "ram_gb": 64.0, "ram_avail_gb": 40.0, "disk_free_gb": 600.0, "rsync": "/usr/local/bin/rsync", "trash": "/usr/local/bin/trash",
            "gate": {"start_fraction": 0.5, "ceiling_factor": 2.0, "load_limit": None, "memory_limit": "warn", "memory_level": 1}}
    base.update(more)
    return base


def config(**link):
    c = cg.store.default_config()
    c["link"] = dict(c["link"], **link)
    return c


def state(*remote_jobs):
    s = cg.store.default_state()
    for i, (name, cores, gb) in enumerate(remote_jobs, 1):
        s["running"].append({"ticket": "t-%d" % i, "seq": i, "lane": "L", "who": "", "label": "", "cores": 0, "pids": [4242], "since": "x", "since_ts": 1.0,
                             "remote": {"peer": name, "cores": cores, "mem_gb": gb, "phase": "running"}})
    return s


class Qualify(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="qual-", dir=helpers.TMPROOT))
        self.repo = os.path.join(self.dir, "repo")
        make_repo(self.repo, {"Package.swift": "// swift-tools-version:5.7\n", "a.txt": "x\n", "sub/b.txt": "y\n"})

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def reason(self, argv, cwd=None, lane="L", cfg=None, offer="all"):
        job, why = cg.qualify.job_reason(cfg or cg.store.default_config(), lane, argv, cwd or self.repo, offer)
        return why if why else job

    def test_check_jobs_qualify_in_every_form(self):
        for argv in (["swift", "test"], ["cargo", "test", "--release"], ["ctest"], ["go", "test", "./..."], ["make", "check"], ["gmake", "test"],
                     ["pytest", "-q"], ["python3", "-m", "pytest"], ["python3", "-m", "unittest", "discover"],
                     ["/bin/sh", "-c", "cd sub && swift test 2>&1 | tail -20"], ["/bin/zsh", "-c", "make check | tee out.log"]):
            job = self.reason(argv)
            self.assertNotIsInstance(job, str, (argv, job))
            self.assertEqual(job.kind, "tests")

    def test_the_relative_directory_follows_a_leading_cd(self):
        job = self.reason(["swift", "test"], cwd=os.path.join(self.repo, "sub"))
        self.assertEqual(job.rel, "sub")

    def test_builds_wait_for_a_lane_set_to_all(self):
        self.assertIn("builds stay here", self.reason(["swift", "build"]))
        cfg = cg.store.default_config()
        cfg["lanes"]["L"] = {"offload": "all"}
        self.assertEqual(self.reason(["swift", "build"], cfg=cfg).kind, "build")
        self.assertIn("builds stay here", self.reason(["make"], cfg=cfg, offer="tests"))

    def test_a_lane_with_offload_off_names_itself(self):
        cfg = cg.store.default_config()
        cfg["lanes"]["L"] = {"offload": "off"}
        self.assertEqual(self.reason(["swift", "test"], cfg=cfg), "lane L: offload is off")

    def test_xcode_signing_arm64_and_browsers_never_go(self):
        for argv, word in ((["xcodebuild", "test"], "Xcode"), (["xcrun", "xcodebuild"], "Xcode"), (["codesign", "-s", "x", "a"], "signing"),
                           (["notarytool", "submit"], "notarizing"), (["swift", "test", "--arch", "arm64"], "arm64"), (["make", "check", "ARCH=arm64"], "arm64"),
                           (["cc", "-arch", "x86_64", "a.c"], "arm64"), (["playwright", "test"], "browser"),
                           (["xcrun", "simctl", "boot"], "Xcode")):
            self.assertIn(word, self.reason(argv), argv)

    def test_a_command_that_is_not_simple_stays_here(self):
        for text in ("swift test; rm -rf x", "swift test || true", "make check > out.txt", "swift test & echo", "echo a && swift test && echo b", "(swift test)"):
            self.assertEqual(self.reason(["/bin/sh", "-c", text]), "the command is not a simple one", text)

    def test_a_path_outside_the_repo_stays_here(self):
        for text in ("make check OUT=/Users/someone/x", "cd ~/dev && make check", "make check LOG=~/log", "cd %s && make check" % shlex.quote(os.path.join(self.repo, "sub"))):
            self.assertIn("a path Sofia does not have", self.reason(["/bin/sh", "-c", text]), text)

    def test_a_directory_that_is_not_a_git_work_tree_stays_here(self):
        outside = tempfile.mkdtemp(prefix="loose-")
        self.addCleanup(shutil.rmtree, outside, True)
        loose = outside
        self.assertEqual(self.reason(["make", "check"], cwd=loose), "not inside a git work tree")

    def test_a_big_tree_stays_here(self):
        old = cg.knobs.OFFLOAD_MAX_MB
        cg.knobs.OFFLOAD_MAX_MB = 0
        try:
            self.assertIn("over the 0 MB limit", self.reason(["make", "check"]))
        finally:
            cg.knobs.OFFLOAD_MAX_MB = old

    def test_a_package_newer_than_the_peers_swift_is_named(self):
        with open(os.path.join(self.repo, "Package.swift"), "w") as f:
            f.write("// swift-tools-version:5.9\n")
        job = self.reason(["swift", "test"])
        self.assertEqual(cg.qualify.peer_reason(job, peer()), "Package needs Swift 5.9; sofia has 5.7.2")
        self.assertIsNone(cg.qualify.peer_reason(job, peer(swift="5.9.1")))

    def test_the_peer_reasons(self):
        job = self.reason(["make", "check"])
        self.assertEqual(cg.qualify.peer_reason(job, peer(reachable=False, unusable="away, Tailscale down")), "away, Tailscale down")
        self.assertEqual(cg.qualify.peer_reason(job, peer(unusable="no trash command on h (jobs never rm)")), "no trash command on h (jobs never rm)")
        self.assertIn("GB free, needs 5.0", cg.qualify.peer_reason(job, peer(disk_free_gb=1.0)))


class RamSeam(unittest.TestCase):
    def test_the_stand_in_ram_numbers_live_in_two_places_only(self):
        import re
        lib = os.path.join(ROOT, "lib", "cpuguard")
        found = {}
        for dirpath, _, names in os.walk(lib):
            for n in names:
                if n.endswith(".py"):
                    with open(os.path.join(dirpath, n)) as f:
                        for no, line in enumerate(f, 1):
                            for token in ("MEM_PER_CORE_GB", "ram_avail_gb", "mem_asked"):
                                if token in line:
                                    found.setdefault(token, set()).add(n)
        self.assertEqual(found["MEM_PER_CORE_GB"], {"knobs.py", "offload.py"})
        self.assertEqual(found["mem_asked"], {"offload.py", "store.py"})
        self.assertEqual(found["ram_avail_gb"], {"cap.py", "peers.py"})
        self.assertEqual(cg.offload.mem_need(config(), {"lane": "L"}, 3), 6.0)
        self.assertEqual(cg.offload.mem_need(config(), {"lane": "L", "mem_asked": 5}, 3), 5.0)


class Switches(unittest.TestCase):
    def test_the_precedence_is_global_then_job_then_lane_then_default(self):
        table = []
        for default, lane, flag in itertools.product((True, False), ("auto", "yes", "no"), ("auto", "yes", "no")):
            cfg = config(default=default)
            cfg["lanes"]["L"] = {"sofia": lane}
            go, why = cg.offload.wanted(cfg, "L", flag)
            expected = False if flag == "no" else True if flag == "yes" else (False if lane == "no" else True if lane == "yes" else default)
            table.append((default, lane, flag, go == expected, bool(why) == (not go)))
        self.assertTrue(all(row[3] and row[4] for row in table), [r for r in table if not (r[3] and r[4])])

    def test_the_global_switch_off_turns_every_job_local(self):
        cfg = config(enabled=False)
        cfg["links"]["sofia"] = {"host": "h", "enabled": True, "offer": "all"}
        a = cg.offload.assess(cfg, "L", ["make", "check"], ROOT, "yes", [])
        self.assertEqual((a["route"], a["offload"]), ("local", "Sofia is switched off (link sofia off)"))

    def test_no_link_means_no_offload(self):
        a = cg.offload.assess(config(), "L", ["make", "check"], ROOT, "yes", [])
        self.assertEqual((a["route"], a["offload"]), ("local", "no linked Mac"))


class Cap(unittest.TestCase):
    def test_the_cap_is_a_share_of_the_peers_cores_and_ram(self):
        self.assertEqual(cg.cap.cap_cores(config(), peer()), 18)
        self.assertEqual(cg.cap.cap_cores(config(cap_pct=50), peer()), 12)
        self.assertEqual(cg.cap.cap_ram_gb(config(), peer()), 48.0)

    def test_the_cap_never_passes_75_percent_whatever_the_core_count(self):
        for logical in range(1, 33):
            for pct in (1, 25, 33, 50, 67, 74, 75):
                cores = cg.cap.cap_cores(config(cap_pct=pct), peer(logical_cpus=logical))
                self.assertLessEqual(cores * 100, logical * pct, (logical, pct, cores))
                self.assertGreater((cores + 1) * 100, logical * pct, (logical, pct, cores))
            self.assertLessEqual(cg.cap.cap_cores(config(), peer(logical_cpus=logical)) / float(logical), 0.75)

    def test_six_cores_get_four_never_five(self):
        six = peer(logical_cpus=6, pool=6, cores_free=6.0, cores_busy=0.0, ram_gb=64.0, ram_avail_gb=60.0)
        self.assertEqual(cg.cap.cap_cores(config(), six), 4)
        self.assertEqual(cg.cap.cores_room(config(), state(), six), 4.0)
        self.assertIsNone(cg.cap.blocked_by(config(), state(), six, 4, 2.0))
        self.assertEqual(cg.cap.sent_cores(config(), six, 5), 4)
        self.assertEqual(cg.cap.sent_cores(config(), six, 6), 4)
        self.assertIn("4 cores", cg.cap.blocked_by(config(), state(), dict(six, cores_busy=1.0), 5, 2.0))

    def test_one_logical_core_has_a_cap_of_zero_and_blocks(self):
        one = peer(logical_cpus=1, pool=1, cores_free=1.0, cores_busy=0.0, cores_in_use=0)
        self.assertEqual(cg.cap.cap_cores(config(), one), 0)
        self.assertEqual(cg.cap.cores_room(config(), state(), one), 0.0)
        self.assertEqual(cg.cap.sent_cores(config(), one, 1), 1)
        self.assertIn("0 cores", cg.cap.blocked_by(config(), state(), one, 1, 1.0))

    def test_her_own_work_counts(self):
        busy = peer(cores_busy=15.0)
        self.assertEqual(cg.cap.cores_room(config(), state(), busy), 3.0)
        self.assertIsNotNone(cg.cap.blocked_by(config(), state(), busy, 4, 8.0))
        self.assertIsNone(cg.cap.blocked_by(config(), state(), busy, 3, 6.0))

    def test_booked_jobs_and_starting_jobs_count_too(self):
        self.assertEqual(cg.cap.committed_cores(peer(cores_busy=2.0, cores_in_use=10), 0), 10)
        self.assertEqual(cg.cap.committed_cores(peer(cores_busy=5.0, cores_starting=4, cores_in_use=3), 0), 9.0)

    def test_our_jobs_she_has_not_shown_yet_count_and_visible_ones_do_not_double(self):
        s = state(("sofia", 4, 8.0))
        self.assertEqual(cg.cap.unseen(s, peer()), (4, 8.0))
        self.assertEqual(cg.cap.unseen(s, peer(marks=["mbp-t-1"])), (0, 0.0))
        self.assertEqual(cg.cap.unseen(s, peer(name="other")), (0, 0.0))

    def test_ram_is_capped_by_what_she_is_using(self):
        loaded = peer(ram_avail_gb=20.0)
        self.assertEqual(round(cg.cap.ram_room_gb(config(), state(), loaded), 1), 4.0)
        self.assertIn("RAM cap", cg.cap.blocked_by(config(), state(), loaded, 1, 5.0))
        self.assertIsNone(cg.cap.blocked_by(config(), state(), loaded, 1, 4.0))

    def test_never_over_the_cap_for_any_load_job_or_cap(self):
        checked = 0
        for pct, busy, in_use, starting, avail, cores, mem, unseen_n in itertools.product(
                (1, 25, 50, 75), (0.0, 4.5, 11.0, 17.5, 18.0, 23.0), (0, 6, 18), (0, 3), (60.0, 20.0, 16.0, 1.0), (1, 4, 9, 24), (1.0, 8.0, 20.0, 70.0), (0, 2)):
            cfg = config(cap_pct=pct)
            p = peer(cores_busy=busy, cores_in_use=in_use, cores_starting=starting, ram_avail_gb=avail)
            s = state(*[("sofia", 2, 4.0)] * unseen_n)
            if cg.cap.blocked_by(cfg, s, p, cores, mem) is None:
                checked += 1
                sent = cg.cap.sent_cores(cfg, p, cores)
                self.assertLessEqual(cg.cap.committed_cores(p, cg.cap.unseen(s, p)[0]) + sent, p["logical_cpus"] * 0.75 + 1e-9, (pct, busy, in_use, starting, cores))
                self.assertLessEqual(cg.cap.committed_ram_gb(p, cg.cap.unseen(s, p)[1]) + mem, p["ram_gb"] * 0.75 + 1e-9, (pct, avail, mem))
        self.assertGreater(checked, 100)

    def test_taking_jobs_until_blocked_stops_at_the_cap(self):
        p = peer(cores_busy=7.0, ram_avail_gb=50.0)
        sent = 0
        s = state()
        while cg.cap.blocked_by(config(), s, p, 4, 8.0) is None:
            s["running"].append({"ticket": "t-%d" % (len(s["running"]) + 1), "seq": 1, "lane": "L", "who": "", "label": "", "cores": 0, "pids": [4242], "since": "x", "since_ts": 1.0,
                                 "remote": {"peer": "sofia", "cores": 4, "mem_gb": 8.0, "phase": "copying"}})
            sent += 4
        self.assertLessEqual(7.0 + sent, 18)
        self.assertGreater(7.0 + sent + 4, 18)

    def test_a_job_bigger_than_the_cap_is_shrunk_to_the_cap_and_waits_for_room(self):
        p = peer(cores_busy=0.0)
        self.assertEqual(cg.cap.sent_cores(config(), p, 24), 18)
        self.assertIsNone(cg.cap.blocked_by(config(), state(), p, 24, 8.0))
        self.assertIsNotNone(cg.cap.blocked_by(config(), state(), peer(cores_busy=1.0), 24, 8.0))


class PeerView(unittest.TestCase):
    def test_the_peers_own_gates_are_the_one_admission_test(self):
        busy = peer(running=1, cores_in_use=10, cores_free=0.5)
        self.assertEqual(cg.admission.peer_blocked_by(busy, 4), "cores")
        self.assertIsNone(cg.admission.peer_blocked_by(peer(running=1, cores_in_use=4, cores_free=9.0), 4))
        self.assertEqual(cg.admission.peer_blocked_by(peer(running=1, cores_in_use=42, cores_free=9.0), 4), "ceiling")
        warn = peer(running=1, cores_in_use=4, cores_free=9.0, gate=dict(peer()["gate"], memory_level=2))
        self.assertEqual(cg.admission.peer_blocked_by(warn, 4), "memory")
        self.assertIsNone(cg.admission.peer_blocked_by(peer(running=0, cores_free=0.0), 4))

    def test_the_probe_text_becomes_a_peer(self):
        self.assertAlmostEqual(cg.peers.vm_available_gb(VM, 4096), 3750 * 4096 / float(1 << 30))
        status = {"version": "0.1.9", "logical_cpus": 24, "pool": 22, "cores_free": 17.0, "cores_busy": 6.0, "cores_in_use": 0, "running": [{"who": "mbp-t-3"}], "queue": [],
                  "memory": {"level": 1}, "memory_limit": "warn"}
        text = "@arch\nx86_64\n@os\n12.7.6\n@swift\nswift-driver version: 1 Apple Swift version 5.7.2 (x)\n@ram\n68719476736\n@pagesize\n4096\n@vm\n" + VM + \
               "@disk\n/dev/disk 1000 1 524288000 1% / /\n@rsync\n/usr/local/bin/rsync\n@trash\n/usr/local/bin/trash\n@guard\n/x\n@perl\n/usr/bin/perl\n@status\n" + json.dumps(status) + "\n"
        p, why = cg.peers.parse("sofia", "h", text)
        self.assertIsNone(why)
        self.assertEqual((p["arch"], p["os"], p["swift"], p["ram_gb"], p["disk_free_gb"], p["marks"], p["unusable"]), ("x86_64", "12.7", "5.7.2", 64.0, 500.0, ["mbp-t-3"], None))
        gone, why = cg.peers.parse("sofia", "h", text.replace("@trash\n/usr/local/bin/trash\n", "@trash\n"))
        self.assertIn("no trash", gone["unusable"])
        noperl, why = cg.peers.parse("sofia", "h", text.replace("@perl\n/usr/bin/perl\n", "@perl\n"))
        self.assertIn("no /usr/bin/perl", noperl["unusable"])
        broken, why = cg.peers.parse("sofia", "h", text.replace("@status", "@x"))
        self.assertIsNone(broken)


class Verbs(GuardCase):
    def test_link_set_default_and_the_global_switch_persist(self):
        self.assertEqual(self.cli("link", "set-default", "off").returncode, 0)
        self.assertEqual(self.cli("link", "sofia", "off").returncode, 0)
        link = self.status()["link"]
        self.assertEqual((link["enabled"], link["default"], link["cap_pct"]), (False, False, 75))
        self.cli("link", "sofia", "on")
        self.cli("link", "set-default", "on")
        self.assertEqual(self.status()["link"], {"enabled": True, "default": True, "cap_pct": 75})

    def test_the_cap_can_be_lowered_and_never_passes_75(self):
        self.assertEqual(self.cli("link", "set-cap", "60").returncode, 0)
        self.assertEqual(self.status()["link"]["cap_pct"], 60)
        for bad in ("76", "100", "0", "-5", "x"):
            r = self.cli("link", "set-cap", bad)
            self.assertNotEqual(r.returncode, 0, bad)
        self.assertEqual(self.status()["link"]["cap_pct"], 60)

    def test_a_config_edited_past_the_cap_is_refused_on_read(self):
        with open(os.path.join(self.home, "config.json"), "w") as f:
            json.dump({"link": {"cap_pct": 90}}, f)
        r = self.cli("status", "--json")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.status()["link"]["cap_pct"], 75)
        self.assertTrue([n for n in os.listdir(self.home) if n.startswith("config.json.corrupt")])

    def test_link_add_rm_and_the_lane_flags(self):
        self.assertEqual(self.cli("link", "add", "sofia", "--host", "js-mac-pro").returncode, 0)
        self.assertEqual(self.cli("link", "add", "bad name", "--host", "x").returncode, 2)
        self.assertEqual(self.cli("link", "add", "x", "--host", "-oProxyCommand=x").returncode, 2)
        s = self.status()
        self.assertEqual([(p["name"], p["host"], p["reachable"], p["unusable"]) for p in s["peers"]], [("sofia", "js-mac-pro", False, "not looked at yet")])
        self.assertEqual(self.cli("lane", "set", "L", "--sofia", "no", "--offload", "all").returncode, 0)
        lane = [l for l in self.status()["lanes"] if l["name"] == "L"][0]
        self.assertEqual((lane["sofia"], lane["offload"]), ("no", "all"))
        self.assertEqual(self.cli("link", "rm", "sofia").returncode, 0)
        self.assertEqual(self.cli("link", "rm", "sofia").returncode, 1)
        self.assertEqual(self.status()["peers"], [])

    def test_the_status_fields_validate_against_the_schema(self):
        self.cli("link", "add", "sofia", "--host", "h")
        schema = json.load(open(os.path.join(ROOT, "docs", "status-schema.json")))
        self.assertEqual(validate(self.status(), schema), [])

    def test_link_has_help_for_every_verb(self):
        for verb in ("add", "rm", "ls", "check", "refresh", "sofia", "set-default", "set-cap"):
            r = self.cli("link", verb, "--help")
            self.assertEqual(r.returncode, 0, verb)


if __name__ == "__main__":
    unittest.main()
