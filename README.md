# CPU Savior

One door every heavy job waits at. Agents queue instead of blasting the Mac.

**CPU Savior** is the name people see: the menu-bar app (`CPU Savior.app`, bundle id `com.jshriver.cpusavior`). The
mechanism keeps its working names, because live machines already call them: the CLI `cpu-guard`, the hook
`cpu-guard-door`, the data folder `~/.cpu-guard/`, the Swift target `CPUGuard`.

A security guard at the door, not a bouncer: it decides who goes in next. It never pauses
(SIGSTOP), stops or kills anything that is already running. Spec: `PLAN-cpu-guard.md` in the vault
folder `10-dev/CPUsavior/`.

## What it gates

A PreToolUse hook on Bash (`hooks/cpu-guard-door`) spots heavy commands, by the first word of each
command segment (so `cd x && make` counts, `echo "make sure"` and `git commit -m "run make"` do not):

`make` `gmake` `ninja` `waf` (also `python3 waf`) `xcodebuild` (not `-list`, `-version`, `-showsdks`,
`-showBuildSettings`) `xcrun xcodebuild` `swift build|test` `cargo build|test|run|bench|install`
`cmake --build` `ctest` `go build|test` `npm|pnpm|yarn|bun run build` `pnpm|yarn build`
`pytest` with workers (`-n N|auto`, `--numprocesses`; plain `pytest` passes), `build*.sh` scripts (incl. J Tools `build-slot.sh`), also behind `sh|bash|zsh|dash|ksh` flags (`bash -x build.sh`; `-n` only checks syntax and passes).

Headless-browser jobs (incident 2026-12-08 20:37: 10 agents ran `render.py` in parallel, ~80 Chrome
processes, load 366), after an optional `timeout [opts] DURATION` / `gtimeout` prefix:
`python3 …/real-search/…/render.py <url>` (any `python*` or `*/python*`), `search.py google|yandex`
from real-search (the only engines that launch render.py; `search.py` has no render flag), `playwright`
or `npx|pnpm exec playwright` with `test|screenshot|pdf|open|codegen|cr|ff|wk` (not `--version`,
`install`, `--help`), `node` on a script path containing `puppeteer` or `playwright`. A `render.py`
outside real-search, `echo render.py`, `grep playwright file` pass. No -j edits for these.

A heavy command inside `sh|bash|zsh|dash|ksh -c "..."` (any flags: `-lc`, `-o pipefail -c`, nested) is gated by
its own kind, and its text gets the same rewrites as a plain command, inside its own quotes; `env -i` and `sudo` are
handed the caps. `bash -c "echo make"` passes. A text quoted oddly (unquoted, `$'...'`, split over two quotes) is quoted
afresh; one that also holds a value the outer shell fills in (`'make -j '$N`) stays as typed: gated, env caps apply, and
`cpu-guard.log` says it is not capped. A build inside `$(...)` or backquotes, also within double quotes, is gated and capped too.

Job counts: every spelling is held to the grant (`-j`, `-jN`, `-kj N`, `--jobs`, `--parallel`, `-jobs`, `go -p`).
A number at or below the grant runs as typed; if `enter` prints
nothing, the smaller of it and the lane's cores; 0 or none, the lane's cores. A ninja that joins the FIFO gets
`-j` only when there is no jobserver. `-j$N` becomes the smaller of `$N` and the grant when the line runs. Also held: test
workers (`pytest -n`, `swift test --num-workers`, `xcodebuild -parallel-testing-worker-count` and its `-maximum-...` kin) and settings
typed on the command (`MAKEFLAGS`, `GNUMAKEFLAGS`, `JOBS`, `CARGO_BUILD_JOBS`, `CMAKE_BUILD_PARALLEL_LEVEL`, `CTEST_PARALLEL_LEVEL`).
`cpu-guard run` uses the same code (`fit_argv` in the door), so a command behind it is held the same way.

Plus **custom rules** (`cpu-guard rule add`, below): any command that matches one is gated as kind `custom`
by the same segment logic (first command word, after `nice`, `time`, `cd x &&`, pipes). A typed number (`-j 8`, `--jobs=8`) is held to the grant; nothing is ever added.

Caps that survive the wrapper:

- `xargs -P N`: N is lowered to the granted cores, each child gets `max(1, granted // N)` jobs (flag rewritten,
  caps re-set with `env`), and `-P 0` becomes the granted cores with one job each. Gated as typed, uncapped and
  logged: a `-P` that is not a plain number (`$N`, `$(nproc)`) and `xargs` inside `xargs`.
- `sudo` strips the environment, so the caps go through as `sudo VAR=value ...`, and `cmake --build`, `cargo`,
  `ninja` and `waf` also get `-jN` in the command. `sudo` accepts `VAR=value` when the matched sudoers rule is
  `ALL` or has `SETENV` (a macOS admin account); under a narrower rule `sudo` refuses the command.
- An explicit `-jN` inside `sh -c "..."` stays as typed, also under `xargs` or `sudo`.

Not gated: `command -v|-V make` and `sudo -l make` (they only look the tool up), `ssh` / `ssh-rc` (the work runs on the other Mac), anything inside quotes or heredoc
text, commands that already carry `cpu-guard enter` / `cpu-guard run`.

The hook does not rewrite the command (a rewrite needs an auto-approve, which is a permission
bypass). It denies it and hands the agent the exact command to send instead:

```
__cg=$(~/.claude/scripts/cpu-guard enter --holder $$ --lane Jtools --cores 4 --mem 8 --kind waf --who 54a32719 --label 'waf build'); __cgrc=$?; if [ "$__cgrc" -ge 128 ]; then (exit "$__cgrc"); else eval "$__cg"; fi && ./waf build -j"${CPU_GUARD_JOBS:-4}"
```

`enter` waits in line, then prints `export` lines and traps that give the slot back when
the agent's shell ends: `EXIT` leaves with the shell's exit status, `TERM`, `INT` and `HUP` leave with 143, 130 and 129; every handler disarms all four first, so `leave` runs once. The deny text also says where the job would stand (`CPU Savior: you'll be #2 in line
for 4 cores (1 job ahead: t-1096 thekitchen); 1.6 free now; 3 running.`); when anyone is ahead or the cores are not
free the agent is told to use `run_in_background: true`. To ask for another size the agent changes `--cores N`. The
door takes one CPU reading (0.25 s) for this; a reading that fails leaves the line unread, logged to door-errors.log,
and the command is still gated. Once the gated command is sent the agent is in line and
must not retry.

## Lanes, cores, priority

- **Pool** = cores the guard hands out. Auto = the calculated pool minus the **reserve**. Calculated = the
  smaller of logical CPUs and floor(RAM in GB / 2) (MBP 10 threads, 32 GB = 10; Sofia 24 threads, 64 GB = 24),
  read with `sysctl hw.logicalcpu hw.memsize`. If either cannot be read the CLI says so (and `enter` fails
  open, logged); it never guesses a number.
- **Reserve** = cores held back for J to use the Mac (default 2): MBP auto pool 10 - 2 = 8, two 4-core
  builders at once. `cpu-guard pool reserve N` (0 or more; refused when it leaves no cores).
  `cpu-guard pool set N` sets the pool by hand and is taken as given (no reserve taken off); `pool auto`
  (or `pool set auto`) goes back to calculated minus reserve; `status` shows which one is in use (`auto` / `set`).
- **Load gate**, off by default: with free cores and the gate off, a job never waits. `pool set-load N`
  turns it on: while at least one admitted job is running, the head of the line also waits until measured
  CPU busy (user + system, `host_statistics` ticks over 0.25 s) is under N percent (1-100). `auto` = the
  share of cores outside the reserve (MBP 80%); `off` turns it off. With nothing running the head goes in at
  any load. Nobody behind the head jumps ahead; `status` shows `blocked_by: "load"`.
  Why not the load average any more (0.1.3-0.1.6): macOS load average counts every runnable and waiting
  thread on the Mac. On 2026-12-12 20:38 it read 176 with the CPU about 75% busy and 6 cores free, and the
  gate (limit 11) held a 4-core job for 15 minutes. A `load_limit` left in `config.json` is dropped on the
  next CLI read, logged (`config: retired load_limit=...`).
  Each waiting job's `blocked_by` is one of `door closed`, `disk job`, `disk`, `cores` (also sent for a reached ceiling), `ram`, `load`, `memory`, or `ready` (nothing holds it: it goes in at
  its next poll; `lane busy` is never sent since 0.1.9). A job behind a blocked head shows the head's reason. `reason` says it
  with numbers, the deciding fact first so a cut-off line keeps it: `1.6 free, needs 2 to start (4 cores)`,
  `ceiling reached, needs 4 cores`, `memory pressure warn`, `door closed`, `behind thekitchen (t-1096, #1)`.
- **Memory gate**, on by default (`warn`), added 0.1.9: `pool set-memory off|warn|critical`. While at least one
  admitted job is running, the head of the line also waits while macOS memory pressure
  (`kern.memorystatus_vm_pressure_level`, read in-process through libSystem `sysctlbyname`: 1 normal, 2 warn,
  4 critical) is at the chosen level or worse: `warn` holds at warn and critical, `critical` only at critical,
  `off` never. With nothing running the head goes in at any pressure, so a Mac that sits in warn from other
  apps cannot wedge the line. A held job keeps its place (strict line, nobody behind jumps ahead), is re-checked
  every poll like the load gate and goes in as soon as pressure drops and cores are free. `status` shows
  `blocked_by: "memory"` (text: `memory pressure warn`), `memory: {pressure, level}` and `memory_limit`. A reading
  that cannot be taken is a `GuardError`, logged like a failed CPU reading (`status` exits 1; `enter` logs `enter failed`
  and, as for every `enter` failure, lets the job through ungated, PLAN section 1), never a silent pass. Running jobs are
  never touched; the gate only holds new ones at the door. Why: 2026-12-12 23:03, 8 of 8 pool cores busy, 32 GB
  Mac, about 11 GB in the compressor and 3.1 GB of swap used, and nothing stopped one more heavy build starting.
- **Lane** = one project or agent. Name = git repo name (a worktree or submodule gives its main repo's
  name, a bare `x.git` gives `x`), else the folder name. Read from git's own files (`.git`, `gitdir:`,
  `commondir`), no `git` process, one resolver for `enter`, `run`, the door and `procs`.
  Override with env `CPU_GUARD_LANE` or `CPU_GUARD_LANE=x make`.
  A lane is created with its first job: 4 cores (`status --json` sends it as `default_cores`), `normal`, door `open`.
- **Cores**: a job asks for its own (`enter --cores N`, `run --cores N`; the door writes `--cores N` into the gated
  command, the lane's number, for the agent to change). A job that does not ask gets its lane's cores. Either way
  capped at the pool, and held to it with `-j<cores>`. Changing a lane's cores
  while its job runs is allowed: the running job keeps the cores it was let in with, the change applies to
  the lane's next run. `lane set` prints and logs `lane X: t-N keeps 4 cores until it ends; its next run gets 2`;
  `status --json` running entries carry `cores` (granted), `lane_cores` and `cores_changed`.
- **Priority** `high` / `normal` / `low`. **Door** `open` / `closed` (closed: its jobs wait, the
  running one is untouched).
- **Rule (0.1.9):** cores go to jobs by what the Mac really uses, not to lanes by booking. Many jobs from one lane
  or one agent may run at once. Order of service = priority, then arrival (strict line, no backfill). The head
  (first job whose door is open) goes in when all hold:
  - `needs x start_fraction <= free` (`start_fraction` default 0.5, `pool set-start-fraction 0.5..1.0`: declared cores
    are a cap, `-jN`, and measured use runs far below it; 17:41 had 0.8 of 4 in use), where `free = idle_cores - reserve - starting`: `idle_cores` = logical CPUs x the Mac's idle
    share, smoothed (exponential, `IDLE_TAU_S` 6 s) over every poll (waiters and `status`, which the app polls) and kept in `state.json` (`cpu_idle`) so it survives
    between CLI calls (one 0.25 s sample swung 7.9% to 31.8% idle in 4 s on this Mac); `reserve` = J's cores
    (`pool reserve`, default 2); `starting` = the full size of every job let in less than `RAMP_S` (30 s) ago.
  - `counted + needs <= ceiling`, `counted` = `admission.booked`: each running job's declared cores for its first 120 s (`CORES_SETTLE_S`), then
    1.5 x its recent peak use (`cores_peak`, kept by `usage.cpu_update`, fading with `CORES_PEAK_TAU_S` 120 s), at least 1, never more than it
    declared, and the declared cores again whenever its use cannot be read; `ceiling` = floor(ceiling_factor x pool), `ceiling_factor` default 2.0
    (`pool set-ceiling 1.0..3.0`): a bound on how many jobs start at once; real use is the free check above. Status: `cores_in_use` (declared),
    `cores_counted`. Before 0.1.13 declared cores counted all the way, so idle jobs held the line (2026-12-22: 16 booked, 2 used).
  - the load gate (when on) and the memory gate, as before.
  - at most one job goes in per poll tick (`last_admit_ts` in `state.json`), so a line of waiters cannot all go
    in on one stale reading.
  With nothing guarded running the head always goes in (other apps' load can never wedge the line). A head that
  does not fit holds everyone behind it. The load average is never used to admit (shown in `status` only). Jobs
  run at the QoS they were started with: the guard never nices, `taskpolicy`s or backgrounds anything (background
  QoS pins work to the E-cores on Apple Silicon). Dead holders and waiters are cleared on every pass, every
  `status` read included. Liveness is read in-process from the kernel's process table (`live_pids`:
  libproc `proc_pidinfo`, short BSD info, no `ps` spawned while the lock is held): a zombie (exited, not
  yet waited for, which a signal-0 probe calls alive) is dead, and another user's process (where a
  signal-0 probe gets EPERM, as in a sandbox) is alive. A process table that cannot be read is an
  error, never a guess. It used to be a `ps` call with a 5 s timeout under the lock; at load ~180
  it timed out, the waiter failed open and ran ungated, out of line and over the pool. Setting changes apply to the next admission only.
  Why (2026-12-14 17:41): pool 8, two jobs booked 4 cores each while each used 0.8 of a core, the Mac 58% idle, and
  11 jobs waited 20-44 minutes on "lane busy".
- **Disk hold** (0.1.18). Programs stuck waiting on disk use no CPU, so the free-core check cannot see a disk jam. Every poll counts the
  processes whose `ps -axo state=` starts with `U` (`disk.waiting`), smoothed as the median of the last three readings taken at least 1.5 s apart
  (one spike never holds; a job that arrives on the very first high reading still goes). While the count is over the limit no new job starts,
  head or backfill (`blocked_by: "disk"`); it lets go after 60 s below 0.8 of the limit (so a swinging count does not flap), and in any case once the count has not been over the limit for 10 min, so a spike cannot hold a busy day. With nothing of ours running the head still goes.
  **Normal** is this Mac's own: one figure per clock hour (25th percentile of its samples, at most one per 5 min, at least 3), the lowest quarter of the
  last 7 days (so three hours in four must be busy before it moves), learned from 6 counted hours on. **Limit** = max(3 x normal, normal + 24, 1.5 x logical CPUs); until learned, 2 x logical CPUs. Samples taken while
  holding or at 0.8 of the limit and up are set aside, so a jam cannot raise its own normal; only a hold 24 h unbroken is a lasting change, and then the set-aside hours
  become the history (seven days just under the limit count as normal too, once every older figure is out). After 10 min of holding one job (the head, by the normal gates) is let in, then the 10 min start over; no backfill
  while holding. A count that cannot be read holds nothing, except that a hold already on stays on for at most 60 s of unread counts. A linked Mac that reports `disk_holding` takes nothing beside its running jobs.
  Nothing is ever killed, paused or lowered.
- **`--disk`** (`run`, `enter`): the job fills or mounts disks. One at a time, and never started beside a running `--first` job
  (`blocked_by: "disk job"`). The line passes a held disk job as it passes a closed lane; it keeps its place.
- **`--first`** (`run`, `enter`, `adopt`): ahead of every lane priority, still through the gates; while it runs, disk jobs wait. It waits for a disk job that already runs, and the line passes it meanwhile. Several may
  run together. `adopt --first` marks a process that already runs, so a disk job running at that moment stays beside it. A marked job started inside a running marked job (`parents`) does not wait for it. Both flags live on the entry, so they end with it.
  `--disk` and `--first` jobs never go to a linked Mac.
- **Idle jobs** (0.1.19). A running job whose whole process tree has used under 0.05 cores for 10 minutes without a break shows
  `idle for 23m, may be waiting for a person or another program` (ssh, a daemon) on its `status` line (`status --json`: `idle_since`, null when not idle), and `cpu-guard.log` gets one
  `idle t-N ...` line when it starts and one `idle over t-N ...` line when it ends. It uses the job's own CPU samples (`usage.quiet_update`; the
  keeper takes one every 10 s). No reading, or a sample that finds none of the job's processes under its recorded pids, is not idle. A span of over 60 s between readings (the Mac slept, nobody looked) adds nothing. A job
  on a linked Mac is judged there, not here. Information only: nothing is stopped, paused or re-booked and admission does not change.
- **Where you stand**: `enter` / `run` print `CPU Savior: you're #3 in line for 4 cores (2 jobs ahead: t-1096 thekitchen,
  t-1097 thekitchen); 1.6 free now. t-1098, lane Artemis. You're in line; don't retry.` again at once when the place changes, and at
  most every 30 s for a new blocker or an outside-the-line figure that appears or moves by a whole core, and `CPU Savior: you're in — t-1098, lane Artemis, 4 cores, waited 3m10s.` The door's deny
  text says the same in the future tense (`you'll be #3 ...`).
  After "free now" the line names what holds it: `waiting: RAM: 1.5 GB free for jobs, needs 2 GB` (or the ceiling, load, memory
  pressure, a closed door), `the line waits on t-1096: ...` for a job behind the head, and `7.2 cores busy outside the line` when cores
  are short because of other work on the Mac (measured busy minus what the running jobs use), followed by its up to 3 biggest users by program
  name: `6.0 cores busy outside the line: WindowServer 2.1, Xcode 1.8, python3 1.2` (`status --json`: `outside_line`). Names come from the one
  `ps` call per poll that also counts disk waits (`proctable.read_table`, `biggest_users`): the kernel's program name (`ucomm`, at most 16
  characters), never arguments or paths; running jobs' process trees, waiting jobs' waiters and this process are left out. The names never add
  up to more than the figure; when a quarter or more of it is not named the sentence ends `; the rest is short-lived or system` (a compiler
  is gone before `ps` sees it). No process table: the sentence without names. A change of names alone prints no new waiting line.
- **New code reaches waiting jobs (0.1.9)**: a waiting `enter` / `run` checks the code stamp every poll: the entry file
  and every `.py` of the installed package (the release `current` names, or `lib/cpuguard`), by mtime and size. When it has changed and stayed the same for one more poll, and the new file answers `--supports-resume run|enter --option ...` (the waiter's own subcommand and option names) with
  `resume 1` (so a rollback to code without resume or without one of those options, or a file that does not run, never gets the ticket), the waiter logs
  `code changed: waiter t-N pid P re-execs the new code, same ticket` and `exec`s it with a hidden
  `--resume-ticket t-N`: same pid, same ticket, same place in line (`resumed t-N ...` in the log). A new file
  that fails the check is logged once and never run; the waiter keeps its running code. If the file changes again between the check and the switch, the waiter skips that switch and checks
  again once the file has settled. Persisted timestamps
  (`since_ts`, `last_admit_ts`, `cpu_idle.at`) that lie in the future after a clock step back count as stale. `install.sh` puts each file with
  copy-then-rename, so a waiter never sees half a file. A running job is only its child command plus the `run`
  wrapper or the shell's `EXIT` trap, which release by ticket (`leave`), the same in old and new code. State
  only gains fields (`cpu_idle`, `last_admit_ts`, `asked`); the code before 0.1.9 reads and writes them through
  untouched, and this code reads a state file without them. Waiters started by code older than this cannot
  re-exec: they finish under their own rules.
- **Adopt**: `cpu-guard adopt PID --lane L [--label T]` puts an already-running process (an agent build the
  door missed) under lane L: it holds the lane's cores against the pool until it ends (reaped like any
  holder) or `leave --ticket`. It is never paused, stopped or killed. Refused: a process that is not running,
  one already held. `status` marks it `adopted`.
- Parallelism is held to the lane's cores: env (`MAKEFLAGS`, `JOBS`, `CMAKE_BUILD_PARALLEL_LEVEL`,
  `CARGO_BUILD_JOBS`, `CPU_GUARD_JOBS`), explicit `-jN` / `--jobs N` rewritten, and
  `xcodebuild -jobs`, `swift build|test -j`, `ninja -j` added where the tool ignores the env. Tools
  with no knob (npm build, test runners) still count the lane's cores. Every rewritten flag carries its
  own fallback (`"${CPU_GUARD_JOBS:-N}"`: the smaller of the typed number and the lane's cores, else the lane's cores, else 4), so a
  line whose `enter` prints nothing still runs with a limit.

### Results from a linked Mac

A failed or interrupted copy-back, a lost link with results declared, or a run killed here before the copy-back keeps the folder on
the linked Mac: one line says where it is and how to fetch it, `status` lists it, and it is never trashed for you. Exit code 74 when
the job itself passed but its results did not come back. Once the folder is gone there, the next `link refresh` forgets it. A result that is a link out of the job's folder on that Mac is not fetched: the folder is kept and the
log line and the fetch line name it.

With the CPU Savior app closed nothing is gated. A job already waiting leaves the line only when the app has been gone 15 s
(`CPU_GUARD_APP_GONE`), so an app that restarts or updates keeps every waiter in its place. A stop (Ctrl-C, TERM) of a job on a linked Mac
goes to the job's whole process group there, as in a terminal.

A linked Mac whose CPU Savior app is closed takes no jobs: `status`, `link check` and the waiting job's line say
`CPU Savior is not open on <name>` (`needs a newer CPU Savior on <name>` when its guard does not report the app), and the job
runs or waits here. A job already on its way there is not run there and is run here, once. A job already running there goes on to the end.

## Session map and signal path

`bin/cpu-guard` is the entry: it finds the `cpuguard` package (installed: the release named by `~/.claude/scripts/cpu-guard-lib/current`;
repo and app kit: `../lib/cpuguard`), registers itself and its `__version__` with `home.set_entry`, and calls `main.main`. Every module
below is `lib/cpuguard/<file>`; modules call each other as `module.fn()`, never `from module import fn`, so a test patches one place.

Signal path, disk: `admission.read_machine` -> `read_processes` (`proctable.read_table` -> `disk.waiting`) -> `admission.view` -> `disk.judge` (`state.disk`) ->
`blocked_by` (`turned_away`, then the hold) -> `settle` (`disk.let_in`) -> `admission.keep_readings` (`disk.tell`); `say.disk_text` /
`say.disk_job_text` -> the waiting line and status.

Signal path: Bash call -> door `analyze` (tokenize -> `classify`, `shell_c_text` for `sh -c`) -> deny with `enter` (the door reads the
line through `admission.preview`) -> `cmd/enter` or `cmd/run` -> `slots.acquire` (queue -> each poll: one `machine.cpu_reading`,
`knobs.gate_memory` only when the memory gate is on -> under the lock `admission.decide` = `view` (`smooth_idle`, `free_cores`, `ceiling`,
`booked`) -> `line_head` / `blocked_by` (ceiling, free, load, memory) -> `paced` -> admit, `running_entry`; else `line_place` ->
`say.place_text` to stderr) -> `keeper.launch` (`keeper.spawn` double fork; the keeper takes `slots/T.lock`, `jobserver.create` makes `slots/T.fifo`, writes its `keeper` into the entry) -> exports + trap (`cmd/run`: `execute_local`, `keeper.record_pid`) -> build (nested `cmd/run` `execute_nested` -> `jobserver.borrow`; the door and its `fit_argv` read `grants.grant_flags`) -> the keeper's `wake` kqueue sees every pid exit -> `slots.drop_ticket` (`keeper.finish`: audit the FIFO, remove the slot files) -> every waiter's `wake.DirWatch` on `slots/` wakes; `leave` / `reap` (`keeper.settle` probes the lock, `proctable.live_pids` for entries without a keeper).
Linked Mac (lane C): `cmd/run` -> `offload.assess` (switches, `qualify.job_reason`) -> `slots.acquire` queues with `route`/`offload`; once this Mac
has not admitted the job for 15 s, `offload.candidates` (`peers.refresh`, `qualify.peer_reason`) outside the lock, then `offload.route`
(`admission.peer_blocked_by` = the peer's own gates through `blocked_by`, `cap.blocked_by` = the hard cap) -> a running entry with `host` and
`remote` -> `remote.execute` (`cleanup.add` with this run's pid -> `copyback.snapshot` -> `transport.push` -> `transport.ssh_stream` -> `transport.pull` into
`returns/` -> `copyback.merge` -> `cleanup.clean`; the sentinel is the only exit
code believed) -> `slots.drop_ticket`. `link refresh` -> `peers.refresh` + `cleanup.retry`.
The relay that runs a job on the peer ignores every catchable signal; only an outside SIGKILL can stop it, and then the job sees a closed pipe like any killed reader.
By hand: `cmd/adopt` -> `slots.running_entry` (adopted). Views: `cmd/status` -> `status.snapshot` (`STATUS_PARTS` over one `inputs`:
`machine.cpu_reading`, `memory_reading`, `slots.reap`, `smooth_idle`, `free_cores`, `wait_reasons`; `usage.job_cores_used` gives each running
job's `cores_now` (`ps` only while there are not yet two readings), which `usage.measure` works out from the CPU time the job's tree gained
since the last sample (`proc_pid_rusage` own plus ended-children time, parents read before children; a process the guard may not read, such as under `sudo`, is counted from `ps -o time`,
process by process). Limits: a `sudo` child that starts and ends between two samples is not seen; when the outermost unreadable process
ends there is no figure for that one sample (its whole time lands in its parent at once). A process reaped during a scan, after its
parent was read, is missed by that sample and counted again by the next: at most the CPU time it had already been counted for, once,
and the figure never exceeds the CPU count (`ps -S` does not sum exited children on macOS 12 or later, checked 2026-12-22, so there
is no single-snapshot source)) -> JSON / `status.render`. `status`, `procs`, `store` and the schemas in `docs/` are frozen first
for later lanes: fields not sent yet are `x-pending` in the schemas and optional in `store`.

| group | file | block | one job |
|---|---|---|---|
| entry | bin/cpu-guard | `locate`, `attach`, `__version__` | find the package (release pointer or repo layout), load it, hand it the entry path and version |
| errors | errors.py | `GuardError`, `Corrupt`, `Interrupted` | the three ways the guard stops |
| paths | home.py | `guard_home`, `path_of`, `set_entry`, `entry_path`, `version`, `locate` | the data folder; where the entry is and which package it loaded |
| log | log.py | `get_log`, `info`, `error`, `failing`, `recovered`, `log_paths` | the house log (houselog beside the package), or stderr with the cause; a failure that repeats is one line per 5 min |
| files | store.py | `locked`, `atomic_write`, `default_config`, `default_state`, `_check_config`, `_check_state`, `load_config`, `load_state`, `after_unlock` | lock (slow work is put off until it is free), atomic write, check, self-heal; every 0.1.10 field is checked when present and defaulted when absent |
| machine | machine.py | `sysctl_int`, `logical_cpus`, `ram_gb`, `cpu_ticks`, `cpu_reading`, `cpu_busy`, `memory_reading`, `mem_avail_gb`, `vm_pages`, `load_avg`, `host_name` | the one CPU reading (host_statistics, 0.25 s window), the one pressure reading, the one available-RAM reading (host_statistics64: free + inactive + purgeable pages), the one libSystem handle |
| knobs | knobs.py | `pool_size`, `auto_pool`, `busy_limit`, `memory_holds`, `gate_memory`, `start_fraction`, `ceiling_factor`, `mem_reserve_gb`, `backfill_mode` | pool, reserve, load gate, memory gate, start fraction, ceiling, RAM kept for J, backfill mode: the settings admission reads |
| lanes | lanes.py | `lane_cfg`, `ensure_lane`, `lane_need`, `lane_option`, `derive_lane`, `resolve_lane`, `clean_label` | a lane's settings and optional fields; the lane of a folder; a job's size from its lane |
| admission | admission.py | `need`, `mem_need`, `mem_booked`, `charge`, `past_peak_use`, `headroom`, `view`, `View`, `decide`, `settle`, `preview`, `blocked_by`, `line_head`, `wait_reasons`, `mem_needs`, `line_place`, `shadow`, `fits_beside`, `holds_head`, `backfill_pick`, `beside_notes`, `head_eta`, `first_fit_after`, `read_processes`, `outside_users`, `marks`, `keep_readings`, `disk_blocker`, `turned_away`, `smooth_idle`, `smooth_mem`, `free_cores`, `ceiling`, `booked`, `paced` | who goes in next (the head, a job passed over a stalled head, or a backfill that cannot delay the head), why the rest wait, where a job stands |
| disk | disk.py | `waiting`, `judge`, `tell`, `let_in`, `holding`, `shut`, `opens_at` | programs waiting on disk, this Mac's normal and limit, whether new jobs are held |
| history | history.py | `record`, `load`, `estimates`, `learned_mem`, `learned_peak_s`, `trim` | one line per finished job in `history.jsonl`; what a lane and kind usually take in time and RAM, and by when they peak |
| words | say.py | `n_cores`, `n_gb`, `wait_text`, `place_text`, `admit_text`, `fmt_dur`, `now_iso`, `put`, `tell`, `out`, `Relay` | every sentence people read: the one message, durations, the one writer to stdout and stderr, a closed one cannot end the wait |
| processes | proctable.py | `libproc`, `live_pids`, `all_pids`, `exe_path`, `procargs`, `exec_path`, `env_session`, `uid_of`, `table`, `rusage`, `default_holder`, `parse_ps`, `read_table`, `parse_table`, `program_name`, `biggest_users`, `read_ps`, `read_cwds`, `read_uids`, `read_sessions`, `cpu_times`, `held_tree`, `is_agent_row`, `is_runtime_row` | the process table: liveness (libproc, zombie = dead), the shell that called us, ps and lsof readers, uids, Claude session files and the session id a process inherited, exact CPU time per pid (`proc_pid_rusage`) |
| meter | meter.py | `read_rows`, `measure`, `classify`, `owners`, `tally`, `top_of`, `is_protected`, `tick`, `report`, `set_nice` | every process's CPU, named by who started it (in line, agent, Claude itself, J's apps, system, other); the one place that lowers a priority (nice 10, never a signal) |
| use | usage.py | `job_cores_used`, `ps_cores`, `sample_job`, `sample_run`, `measure`, `mem_window`, `recent_peak`, `cpu_update`, `quiet_update`, `quiet_end`, `idle_since` | the cores each running job really uses, and how long it has used none; its RAM footprint now and at peak |
| reload | reload.py | `code_stamp`, `module_files`, `reexec`, `resume_argv`, `remember_argv` | a waiter moves onto newly installed code (entry, release pointer or any module file) with its ticket and place |
| slots | slots.py | `acquire`, `running_entry`, `drop_ticket`, `patch_remote`, `reap`, `caps_env` (with the jobserver exports), `install_signal_raiser` | wait in line, admit or route, release, clear dead holders |
| keeper | keeper.py | `launch`, `spawn`, `holds`, `settle`, `finish`, `sweep`, `record_pid`, `read_pids` | spawn a job's keeper, probe its lock, audit the FIFO at release, remove the slot files |
| keeper process | keeper_loop.py | `serve`, `event_loop`, `poll_loop`, `sample` | the detached process: holds the lock, makes the FIFO (a respawned keeper reuses the job's FIFO untouched; a FIFO lost while the job lives is made fresh with a WARNING), wakes on its pids' exit (kqueue) or polls, samples the job's memory, releases the ticket |
| line proof | claim.py | `waiting`, `withdraw`, `abandoned`, `give_up`, `given_up`, `tickets`, `forget` | the files under `line/`, written without the store lock: a locked `T.wait` proves a waiter still waits, `T.gone` marks a ticket whose release found the lock busy |
| sweep | sweep.py | `reap`, `take`, `report` | the one clean-up of dead, abandoned and given-up holders and waiters; asks each keeper's lock first, respawns a lost keeper, clears orphan slot files (a leaf module, `slots.reap` re-exports it) |
| jobserver | jobserver.py | `create`, `drain`, `borrow`, `parse_auth` | the job's FIFO of slot bytes and the nested client that borrows from it under one gather lock |
| wake | wake.py | `available`, `unavailable_why`, `proc_exit`, `vnode`, `DirWatch` | the kqueue pieces; waiters sleep on `slots/` and wake on any change |
| slot files | slotfiles.py | `directory`, `ensure`, `path`, `tickets_on_disk`, `remove` | the one owner of `slots/T.lock .fifo .pids .gather` names |
| counters | tally.py | `today`, `bump` | per-day counters in state (`keepers_lost`, `slot_leaks`) |
| grants | grants.py | `grant_flags`, `version_of` | how the grant reaches make, ninja, swift, xcodebuild, cargo, cmake: one table for the door and for `run` |
| view | status.py | `snapshot`, `STATUS_PARTS`, `RUNNING_FIELDS`, `QUEUE_FIELDS`, `render` | status JSON (cpu, reserve, real use per job and for the Mac) and text |
| agents | procs.py | `build_procs`, `collect_procs`, `classify_proc` | every process linked to the agent that started it (schema 2: session, outside cores, hot since, lowered; classes; system and J's apps tops) |
| rules | rules.py | `load_door`, `config_rules`, `door_path` | the door's classifier, loaded once; the custom rules |
| link | copyback.py | `snapshot`, `merge` | what was sent; lay the results into the repo without overwriting anything changed here (else `<name>.from-<peer>`) |
| link | peers.py | `refresh`, `read`, `parse`, `trash_megabytes` | read a linked Mac (probe + its `status --json`) into `peers/<name>.json`, single flight, 15 s TTL |
| link | qualify.py | `job_reason`, `peer_reason`, `classify` | which jobs may go (tests by default; never Xcode, signing, arm64), and whether this peer can take this one |
| link | cap.py | `cap_cores`, `cap_ram_gb`, `unseen`, `blocked_by`, `sent_cores` | the hard cap: never above `cap_pct` (75 at most) of the peer's cores or RAM, counting its own work and our jobs it has not shown yet |
| link | offload.py | `wanted`, `assess`, `candidates`, `route`, `door_wants_run` | the switches (global, default, lane, job) and the route decision |
| link | remote.py | `execute`, `Journey`, `check_returns` | copy in, run on the peer, copy back declared results, clean, with phases and times in status |
| link | cleanup.py | `clean`, `retry`, `pending`, `add` | trash the remote temp folder and verify; a failed one is queued and retried by `link refresh` |
| link | transport.py | `ssh_capture`, `ssh_stream`, `push`, `pull`, `interrupt` | the one place ssh and rsync run (env `CPU_GUARD_SSH`, `CPU_GUARD_RSYNC` for tests); the exit-code sentinel |
| link | tree.py | `root_of`, `files`, `size_bytes` | the git tree a job copies |
| commands | cmd/*.py | `add`, `run` in `enter`, `leave`, `run`, `status`, `lane`, `pool`, `adopt`, `procs`, `rule`, `keep` (hidden), `link`, `meter` | one command each: its parser and its run; `cmd/jobargs`, `cmd/argtypes` hold the shared flags and types |
| routing | main.py | `COMMANDS`, `build_parser`, `main` | args -> command; imports every module so one process never mixes two versions |
| door | hooks/cpu-guard-door.py | `classify`, `shell_c_text`, `build_edits`, `gated_command`, `size_flags` | gate heavy commands (also inside `sh -c`); the deny text and the gated command it hands back |

## CLI

```
cpu-guard enter [--lane L] [--cores N] [--mem GB] [--kind K] [--who S] [--label T] [--holder PID]   wait, then print exports + trap
cpu-guard leave [--ticket T] [--rc N]                             give the slot back (N = the job's exit status, recorded as the cause)
cpu-guard run [--lane L] [--cores N] [--mem GB] [--kind K] -- CMD ...                   wait, run, give back, pass the exit code on
cpu-guard status [--json]                                         pool, lanes, running, line, log paths
cpu-guard lane set L [--cores N] [--mem GB|auto] [--priority high|normal|low] [--door open|closed]
cpu-guard lane rm L
cpu-guard pool set N|auto                                         cores the guard hands out (auto = calculated - reserve)
cpu-guard pool auto                                               back to calculated - reserve
cpu-guard pool reserve N                                          cores held back for J (default 2)
cpu-guard pool set-load off|N|auto                                CPU busy % the head waits under while a job runs (default off)
cpu-guard pool set-memory off|warn|critical                       memory pressure the head waits under while a job runs (default warn)
cpu-guard pool set-ceiling F                                      most cores running jobs count for together, F x pool, 1.0-3.0 (default 2.0)
cpu-guard pool set-start-fraction F                               share of a job's cores that must be free to start, 0.5-1.0 (default 0.5)
cpu-guard pool set-mem-reserve GB|auto                            RAM jobs never plan into (default auto = a sixteenth of the Mac's RAM)
cpu-guard pool set-backfill off|safe|easy                         let small jobs start beside a waiting head (default safe)
cpu-guard run --sofia yes|no|auto [--return PATH] -- CMD ...      per job: may it run on Sofia (auto = lane, then default); copy these results back
cpu-guard enter --sofia yes|no|auto ...                           the same switch on enter: it only sets the note in the line (a shell's commands run here); CPU_GUARD_SOFIA=yes|no|auto sets it for enter, run and the door
cpu-guard lane set L [--sofia auto|yes|no] [--offload off|tests|all] [--return PATH ... | --no-return]
cpu-guard link add NAME --host H | rm NAME | ls | check NAME | refresh [NAME]     linked Macs
cpu-guard link sofia on|off                                       the global switch
cpu-guard link set-default on|off                                 do eligible jobs go to Sofia unless told no (default on)
cpu-guard link set-cap N                                          hard cap, 1-75 percent of her cores and RAM, her own work counted (default 75)
cpu-guard adopt PID --lane L [--label T] [--first]                count a running process against the pool
cpu-guard run|enter [--disk] [--first] ...                        --disk: fills or mounts disks, one at a time; --first: goes first
cpu-guard procs [--json]                                          every process linked to the agent that started it
cpu-guard meter tick [--json] [--dry-run]                         sample the Mac, name the users, lower hot agent processes
cpu-guard meter set [--renice on|off] [--cores X] [--after S]     the renice knob (default on, 0.8 cores, 60 s)
cpu-guard rule add --comm NAME | --match GLOB [--label T]         gate one more command
cpu-guard rule ls [--json]  |  rule rm ID
cpu-guard --help | --version
```

### procs: who is using the CPU

`cpu-guard procs [--json]` is one read-only snapshot (it moves, pauses and stops nothing; it writes
nothing; no sudo). Every process is attributed to the nearest `claude` process above it (one agent =
one Claude Code session; the Chrome native host is not a session). A process with none above it (nohup, setsid,
tmux) goes to the live agent whose `CLAUDE_CODE_SESSION_ID` it inherited; macOS hides the
environment of Apple's own binaries, so an orphan made only of those stays unattributed. That session-id match is for display only: such a process is never
reniced. Per agent: folder (its cwd, one
`lsof` call), lane (same derivation as the door), CPU % summed, memory, process count, `gated_cpu`
(inside an admitted job: the job's recorded pids and everything below them) and `ungated_cpu`, and `top`:
its biggest process groups outside the line, each with `kind` / `gate_rule` from the door's own classifier
(`builtin:make`, `builtin:browser`, `custom:r-1`, or null = the door would not gate it). `other` = the
biggest processes that belong to no agent. Schema: `docs/procs-schema.json` (sample `docs/procs-sample.json`).
It takes about 0.2 s. On any failure it still exits 0 and prints `{"error": "..."}` and logs the cause, so a
poller never crashes. The app suggests gating a runaway group with `rule add --comm <name>` (never a `kind`
`agent-runtime` group: Claude Code itself); nothing is gated until J says so.

### meter: who uses the whole Mac, and the renice pass

`meter tick` is the one actor (the app calls it every 10 s; with no app nothing is lowered). It samples every
process twice 0.5 s apart: J's own by exact CPU-time deltas (`proc_pid_rusage`), other users' (root,
`_spotlight`) by `ps` %cpu, flagged `approx` (libproc refuses them without sudo). Classes, first match:
`in_line` (inside an admitted job), `agent_runtime` (Claude Code and its MCP servers), `agents_outside` (a `claude`
process is an ancestor; attributed by `procs` to that session id and folder), `j_apps` (J's uid, inside a `.app`
or a shell J started), `system` (another uid, or under `/System`, `/usr/libexec`, `/usr/sbin`, `/Library/Apple`),
`other`. `procs --json` schema 2 sends them as `classes` (cores, summing to the logical CPUs; scaled down when approximate
readings overshoot, `idle` never negative), plus `system_top`, `j_apps_top`, and per agent `session`, `outside_cores`,
`hot_since`, `reniced`; `status --json` sends `renice` and `reniced_today`.

Renice: on by default. A process of class `agents_outside`, J's uid, at or above `cores` (0.8) on every tick for `after`
seconds (60) gets `setpriority(2, pid, 10)`, once. Never a signal, never `taskpolicy`, never background QoS, never sudo.
Protected whatever the class: anything with no `claude` ancestor, a job inside the door, the guard's own waiters and
`cpu-guard` processes, Pro Tools, Avid, `coreaudiod`, `WindowServer`, `Finder`, `Dock`, or a child of one. A pid that
exits is skipped; EPERM is logged once and never retried. A priority cannot be raised back without root, so every renice
is logged and listed. `--dry-run` reads and reports `would_lower`, writes and lowers nothing. State: `state.meter`
(`streaks` since-times, `reniced`, `refused`, `at`, `day`, `count`); a gap over 35 s between ticks restarts every streak.

### rule: gate more than the built-in list

`rule add --comm ffmpeg` gates every command whose program is `ffmpeg`; `rule add --match '*render-all*'`
gates every command whose command line matches the glob (a glob with no `*?[` means "contains").
Rules live in `config.json` under `rules` (the CLI is the only writer; the same rule twice is one rule;
ids `r-1`, `r-2` are never reused). The door reads them on every Bash call. A malformed rule, a `rules`
that is not a list, or an unreadable `config.json` is skipped and logged to `door-errors.log` (at most
once every 5 minutes): custom rules are off, the built-in list still gates (the door fails open for what
it cannot read). The CLI treats a `rules` that is not a list as a corrupt file (below); a malformed entry
is skipped by `rule ls` and never answers for `rule add`.

- `status --json` is frozen in `docs/status-schema.json` (sample: `docs/status-sample.json`). The 0.1.10 fields (RAM, backfill, keepers,
  linked Macs, renice) are in the same schema marked `x-pending` (optional, not sent yet; the lane that sends one deletes its marker);
  their sample is `docs/status-sample-next.json`. `procs --json` schema 2 is `docs/procs-schema.json` (pending fields marked the same way,
  sample `docs/procs-sample-2.json`). The app builds against these files.
  The menu-bar app reads it and `procs --json` and runs only `lane set`, `pool set`, `pool auto` and `rule add`.
- Nested call with `CPU_GUARD_HELD=1` goes straight through (no second slot).
- `enter` fails open: any internal error prints nothing to stdout, logs it, exits 0, and the job runs
  ungated. If a waiting `enter` is interrupted it prints `exit 130`/`143` so the shell cancels the
  job instead of running it ungated.
- `--holder` defaults to the calling shell (the parent, or the grandparent inside `$(...)`); given, it must
  be a process id of 2 or more. If `ps` cannot tell the shell, `enter` fails open (logged), never a
  guessed holder. A cancel (Ctrl-C, SIGTERM) at any point of `enter`, even before it is in line, is
  `exit 130`/`143`, never an ungated run.
- `run` forwards SIGINT/SIGTERM/SIGHUP it receives to the child, nothing else. The guard sends no
  other signal, ever, and makes no `kill` call (liveness is read from the process table).
- A waiting `enter` whose stderr closes (the agent's pipe went away) stays in line and logs `stderr closed`
  once. Before, it died with BrokenPipeError, failed open and let the build run ungated (8 times on
  2026-12-09, `enter failed: BrokenPipeError` in the log).
- Waiters wake the moment `slots/` changes (a keeper admits or releases) and otherwise poll every 2 s (env `CPU_GUARD_POLL` for tests) for the CPU smoothing; between wakes they use no CPU.

## Data and logs

All under `~/.cpu-guard/` (env `CPU_GUARD_HOME`): `config.json` (pool, reserve, load gate, memory gate, lanes, rules), `state.json`
(running + line), `lock`. Only the CLI writes them, under `flock`, atomically. Each file is checked whole
when read: not JSON, or a value of the wrong kind (a lane's cores, priority or door, the pool, the load
limit, the memory gate, `rules` not a list, a running or waiting entry missing a field or with a pid under 2) makes it
corrupt; an absent key is its default. The CLI moves a corrupt file aside as `<name>.corrupt-<time>`
(logged, with why) and starts fresh. `procs` and the door never move files: `procs` reports
`{"error"}` when any source (`ps`, `lsof`, `state.json`, `config.json`, the door's classifier) cannot be
read, never half a picture; the door still gates the command and leaves the file for the CLI.

Logs (house-kit `houselog.py`, local time, rotated at 5 MB x 3), `cpu-guard status` prints both paths:

- `~/.cpu-guard/logs/cpu-guard.log`: CLI errors plus one line per event: `queued`, `admit`
  (waited, free cores before), `release` (held for), `cleanup` (dead holder or waiter), `lane set`
  (plus `keeps N cores until it ends` when a running job's lane changed), `pool set`, `reserve set`,
  `load gate set`, `memory gate set`, `adopt`, `stderr closed`, `config: retired`, `rule added|removed`, `door: gated`.
- `~/.cpu-guard/logs/door-errors.log`: anything the hook could not do. If it could not classify the
  command, the command goes through ungated; if it could only not read the line (for the "N ahead" text),
  it still gates.
  The `cpu-guard-door` launcher writes its own line here too (at most one per 5 minutes) when `python3` or
  `cpu-guard-door.py` is missing: it lets the command through, never silently.

If the house log itself cannot be opened (`houselog.py` missing, the logs folder not writable) the guard
keeps gating and puts each line on stderr with the cause instead.

Read them: `tail -n 50 ~/.cpu-guard/logs/cpu-guard.log`; entry order is the `admit` lines;
`grep -c cleanup` shows how often a holder died without leaving.

## Install

```
sh install.sh      # copies CLI + hook into ~/.claude, registers the hook (backup in ~/.claude/archive/)
sh uninstall.sh    # removes the entry, Trashes the files, keeps ~/.cpu-guard (--all Trashes that too)
~/.claude/scripts/sync-claude-setup.sh   # carries it to account #2 and Sofia
```

Installed layout: `~/.claude/scripts/cpu-guard` (the entry), `~/.claude/scripts/cpu-guard-lib/houselog.py`,
`~/.claude/scripts/cpu-guard-lib/cpuguard-<VERSION>-<hash>/` (the package, one folder per release),
`~/.claude/scripts/cpu-guard-lib/current` (one line naming the release in use), `~/.claude/hooks/cpu-guard-door` (sh launcher) + `cpu-guard-door.py`.
`install.sh` copies the package into a new release folder, swaps `current` with a temp file and a rename, replaces the entry last,
keeps the previous release and Trashes older ones. `current` is a plain file, not a symlink, because `sync-claude-setup.sh` copies with
`rsync -ric`, which skips symlinks. Edit in this repo, never the installed copies. The pieces find each other by layout, no env override:
the entry loads the package from the release `current` names (installed) or `../lib/cpuguard` (repo, app kit); the CLI loads the door from
`../hooks/cpu-guard-door.py` and `houselog.py` from the folder that holds the package (`cpu-guard-lib/` installed, `../lib/` repo and app kit);
the door loads the CLI from `../scripts/cpu-guard` (installed) or `../bin/cpu-guard` (repo, app kit).
`uninstall.sh` needs `python3` like `install.sh`; without it, it changes nothing. Env for tests: `CPU_GUARD_CLAUDE_DIR`, `CPU_GUARD_SETTINGS`, `CPU_GUARD_HOME`,
`CPU_GUARD_TRASH`.

## The app, and shipping it

```
app/make-app.sh          # CPU Savior.app, universal, smoke-tested (output on /Volumes/MBP 2026/10-dev/CPUsavior-build)
app/make-pkg.sh          # that, then a signed "CPU Savior-<version>.pkg" for goatdapps.com (installs into /Applications)
app/scripts/notarize.sh   # Apple notarizes it; the ticket is stapled and Gatekeeper must accept it
```

- `make-pkg.sh` packages nothing from an app that fails the house-kit gate: `app/scripts/release.sh --check-only
  --app-path <app>` (the kit's Release module, copied as is; `app/scripts/release.conf` is this app's). The signing,
  notarizing and DMG steps of that script are never run for this app; it has its own, below.

- The app carries this repo's CLI, lib, hook, `install.sh`, `uninstall.sh` and `VERSION` in `Contents/Resources/claude-connect/`
  (copied by `make-app.sh`; one source). A friend who installs only the .pkg gets a **Connect to Claude Code** card in the popover
  (and menu items Connect / Disconnect) that runs the bundled `install.sh` / `uninstall.sh` for the current user. No sudo, never
  automatic, every run logged to `~/Library/Logs/CPU Savior/cpu-savior.log`.
- One `VERSION` file drives the app, the kit and the CLI: `make-app.sh` stamps it into the CLI's `__version__`
  (`app/scripts/version.sh cli`). The card shows when the installed `cpu-guard --version` is older than the bundled `VERSION`
  (compared as dotted numbers) or missing.
- Signed and notarized from 0.1.10 on (J, 2026-12-22); 0.1.9 and older are not. `make-app.sh` signs every Mach-O inside out
  with Developer ID Application (hardened runtime, secure timestamp; the app needs no entitlements), `make-pkg.sh` signs the
  package with Developer ID Installer, `notarize.sh` submits and staples it. Identities and the notary keychain profile live
  in `app/scripts/release.conf`; the checks in `app/scripts/signing.sh`. Start these scripts plainly, never with
  `cpu-guard run`: the heavy steps (`swift build`, the app tests) book their own slot, and signing and publishing run with
  none, so a script that signs refuses (exit 2) when started inside a held slot. The door gates every
  `build*.sh`, which is why these two are named `make-*.sh`. A signing step still running after 300 s
  (`CPU_GUARD_SIGN_TIMEOUT`) is ended with everything it started; `notarytool submit` waits 45 min
  (`CPU_GUARD_NOTARY_TIMEOUT`), `notarytool log` and `gh` 10 min (`CPU_GUARD_NET_TIMEOUT`). `--no-smoke` builds without launching the app, names
  the package `-NOSMOKE` and stamps the app as untested. The app also carries its commit and whether the tree was dirty;
  `publish.sh` refuses untested, dirty or another commit. Debug symbols go to `$CPU_GUARD_BUILD/dsym/`, not into the app. Store text: `docs/store-listing.md`.

**Updates (Sparkle 2, from GitHub Releases).** The app's *Check for Updates…* and its daily silent check read
`https://github.com/thuhmadhatter42/CPUsavior/releases/latest/download/appcast.xml`. Each release `cpu-guard-<version>` carries
two assets: `appcast.xml` (one item) and `CPU-Savior-<version>.pkg` (byte-identical to the store's `CPU Savior-<version>.pkg`;
the name has no space because GitHub renames spaces, and the enclosure URL must be the URL GitHub serves). The feed, Sparkle
account (`cpusavior`) and public key are in `app/scripts/release.conf`; `make-app.sh` writes them into Info.plist.
The EdDSA private key lives in the login keychain only. Sparkle's EdDSA signature is the trust for updates, made over the stapled package.

```
git tag cpu-guard-<version> && git push origin main cpu-guard-<version>    # the version is committed and tagged first
app/make-pkg.sh                       # from THAT commit: the app's build number is the commit count
app/scripts/notarize.sh                # before publishing
app/scripts/publish.sh --dry-run       # checks + signs + writes the appcast, no GitHub write
app/scripts/publish.sh                 # draft release -> checks names/sizes/digests -> latest -> both URLs must answer 200
```

- `publish.sh` refuses: a pkg that is unsigned, not stapled or not accepted as Notarized Developer ID; a dirty tree; HEAD not at the tag, or the tag not on origin; a pkg that is another version, was built from
  another commit, or whose app lacks this feed/key; a keychain key that is not the one the app embeds; a missing What's New
  section; a release that already exists with anything but this exact pkg. Every step and failure is logged to
  `$CPU_GUARD_BUILD/logs/publish-<version>.log`. Tests: `tests/test_publish_sh.py` (stand-ins for gh, curl, Apple's checking tools and the keychain tools).
- Sparkle's `generate_appcast` does not do `.pkg` ("does not support package-based (.pkg) updates"); `publish.sh` signs with
  `sign_update` and writes the item. An update asks for the Mac's admin password (Sparkle runs `installer -pkg` as root).
- A copy installed by this .pkg updates. The update from 0.1.9 (ad hoc signed) is run by 0.1.9's own helper, which Sparkle
  refuses for package updates unless it is owned by root inside the app (`Autoupdate/SUInstaller.m`): a copy dragged into a
  folder is not. Install from the .pkg.

## The app's session map

Signal path:

```
Ticker (CPUGuardApp.swift; `Pace.status`: every 1, 2 or 5 s from AppPrefs while the window is open, at least 5 s apart while closed)
  -> GuardModel.refresh -> GuardCLI -> Runner -> cpu-guard status --json -> GuardStatus
  -> MachineModel.sample -> MachineReader (host_statistics CPU ticks, host_statistics64 VM, sysctl vm.swapusage and
     kern.memorystatus_vm_pressure_level, getifaddrs byte counters) -> CPULoad / MemoryStats / NetRate
AgentsModel (own clock, `Pace.procs`: 3 s while the window is open, 6 s while closed) -> cpu-guard procs --json -> ProcsSnapshot -> HotTracker
GuardStatus + ProcsSnapshot -> WorkRows.build (one row per lane: its running jobs, oldest first, its waiting jobs, its agents;
  idle lanes go to Lanes and pool) -> PopoverView (Header, RingsStrip, GuardStrip, WorkRowView or LanesPanel, Footer)
LaneControls / PoolRow -> GuardModel.setCores|setPriority|setDoor|setPool -> cpu-guard lane set | pool set|auto -> read back
Customize sheet (CustomizeTable areas, CustomizePanes previews and extras) -> CustomizeStore (UserDefaults) -> every view
  behaviour.login -> LoginItem (SMAppService.mainApp, macOS 13+)
every failure -> AppLog -> Report attaches the log
```

| group | file | block | one job |
|---|---|---|---|
| routing | `CPUGuardApp.swift` | `AppDelegate`, `Ticker` | start the models; one timer drives the guard read and the machine sample at the `Pace.status` rate |
| routing | `Pace.swift` | `Pace` | how often to read, window open (`RingClock.live`) or closed; one skipped closed procs read stays inside `HotTracker.maxGap` (13 s) |
| routing | `CPUGuardApp.swift` | `StatusLabel` | menu bar face: only the cores in use / pool, in the accent while a job runs |
| machine | `MachineStats.swift` | `MachineReader` | the only block that calls host_statistics, sysctl and getifaddrs |
| machine | `MachineStats.swift` | `CPULoad.between`, `MemoryStats.make`, `NetRate.between`, `MachineText` | ticks to shares, VM pages to Activity Monitor's split, 32-bit counters to rates (wrap-safe), abbreviated text |
| machine | `MachineModel.swift` | `MachineModel` | keep the last readings (also when macOS answers a busy caller with an old copy of its CPU ticks or VM counts); log each source's failure once and its recovery |
| rows | `WorkRows.swift` | `WorkRows.build` | status + agents -> one row per lane with every running job of it oldest first, idle lanes apart |
| rows | `WorkRows.swift` | `WorkRows.furtherFacts` | the facts a further running job's line shows: always its name or ticket |
| view | `PopoverView.swift` | `PopoverView`, `Header`, `GuardStrip`, `Footer`, `PresetChips` | the popover's frame, 380 pt, Axiom layout |
| view | `Rings.swift` | `RingsStrip`, `RingGauge`, `MemoryDetail`, `CPUDetail`, `NetworkDetail`, `HoverCard` | the three rings, their hover details (the CPU one names the biggest programs outside the line, from `outside_line`), the one hover mechanism |
| view | `WorkRowView.swift` | `WorkRowView`, `LaneControls`, `CoreStepper`, `PriorityMenu`, `DoorButton`, `ChangedBadge`, `LanesPanel`, `PoolRow` | one lane's row with its settings on it and a line for each further running job; idle lanes and the pool behind the footer |
| view | `Chips.swift` | `StateChip`, `JobChip`, `UseFact`, `MacFact`, `MemStepper` | a running job's quiet chips: away, polling, idle, beside the line |
| view | `JobFacts.swift` | `JobText.idleChip`, `idleWords`, `WhyLabel.symbol` | the words for a job idle 10 minutes or more (from `idle_since`): chip, hover, the expanded row's sentence; the picture beside what holds a waiting job: door, load, disk |
| view | `FitRow.swift` | `FitRow`, `Fit.widths` | facts in order of importance into the room a line has: texts are cut short first, last one first, and only then the last facts are dropped; on a lane's row the name shortens (8 characters stay) to keep the idle chip whole |
| view | `AgentsView.swift` | `AgentDetails`, `HotBadge`, `OtherRow`, `StaleNote`, `PoolAutoButton` | an agent's process groups and Gate this; busy processes no agent started |
| look | `Look.swift` | `Look` | the house black palette (Axiom layout), type helpers and the one pill shape |
| prefs | `Prefs.swift` | `AppPrefs`, `Ring`, `RingTint` | refresh rate and ring colours, saved; pressure colours |
| prefs | `Presets.swift` | `NamedPresets` | save, load and delete named presets of every area, accent, ring colours and refresh |
| prefs | `LoginItem.swift` | `LoginItem` | start at login through SMAppService.mainApp |
| customize | `CustomizeTable.swift` | `CustomizeArea.display/rows/colors/behaviour/presets` | what each Customize area can switch, defaults minimal |
| customize | `CustomizePanes.swift` | `CustomizePanes`, `ColorsPane`, `BehaviourPane`, `PresetsPane` | each area's live preview and its non-switch controls |
| customize | `Customize.swift` | `CustomizeStore.restore`, `CustomizeSheet.extra` | house kit, extended: put back a preset's switches; draw an area's extra controls |

## Tests

`sh tests/run-all.sh` runs everything under each Python it finds (3.9 and the newest), prints
PASS / FAIL per test, exits non-zero on any failure. Scratch in `tests/tmp`, never the live
`~/.cpu-guard`. Includes J's acceptance test: three fake builds in one lane and across lanes with
different cores and priorities; entry order, one per lane, no jump-ahead, waiters at ~0 % CPU, no
build ever signalled or stopped, every build finishing with its own exit code and full duration.
Order there never rests on a sleep: `launch` waits for each fake build's `queued` line (by its pid)
before the next one starts, a build that must still be running when later ones arrive is held on a
`marks.txt.hold.<name>` file until the test releases it, and a waiter's place-in-line message is read
from its own stderr file.

The app's own tests: `cd app && swift test` (or `app/make-app.sh --test`); they run the real `install.sh` / `uninstall.sh` against a temp folder.

Python 3.9+, stdlib only. Version: `VERSION`; tag `cpu-guard-<version>`.


## RAM per job, backfill, the stalled head, the wrapper (0.1.10, lane A)

- **RAM** is charged at the door like cores. A job's need, first that applies: `--mem GB` (asked), `lane set L --mem GB` (lane), what past runs of
  the lane and kind peaked at (learned: p90 of `mem_peak` x 1.2, three finished runs), 2 GB a core (default). Capped at total minus the reserve.
  `usage.measure` writes `mem_now` and `mem_peak` (summed `phys_footprint` of the job's tree) from every waiter pass and every `status`.
  **The charge lets go after the peak.** A job is charged what it booked (or 1.2 x its peak if that is higher) until it is past its peak. It is past
  its peak once it has run 120 s (`MEM_SETTLE_S`) and either its peak reached 70 % of the booking (`MEM_HIGH_SHARE`) and its use has stayed under
  half that peak (`MEM_LOW_SHARE`) for 120 s, or it has run longer than its lane and kind usually take to reach the peak (p90 x 1.2 of
  `mem_peak_s`, three finished runs; stamped on the job as `mem_peak_by_s` when it is let in). Then the charge is 1.2 x the highest use in the last
  120 s (`mem_window`), at least 1 GB (`MEM_FLOOR_GB`), never more than before, and it climbs with the use at the next sample. A job with a
  default guess (nobody asked, no lane figure, nothing learned) is charged 1.2 x its measured peak, at least 1 GB, once it has run 120 s. A tree
  with an unreadable process or with no process left to read, or one not watched for 120 s without a break, keeps the full charge. A sample older
  than 60 s (`MEM_GAP_S`, `usage.stale`: the Mac asleep, a clock jump, no process table) brings the full charge back, and after such a break the
  usual-time rule is off for that job. `usage.sample_run` writes these figures for both the waiter and the keeper.
  `admission.charge` is the one place this is decided; `status` shows the charge (`mem_need_gb`) beside the booking (`mem_booked_gb`).
  A shrunk booking does not limit the job: nothing stops a running job from growing. What limits the harm of later growth is all at the door:
  - growth shows in available RAM (smoothed over about 6 s) and, once sampled, in the job's peak and so its charge: both leave less for the next job;
  - `mem_reserve_gb` is never handed to a new job;
  - the memory gate (default `warn`) holds new jobs while macOS reports pressure, unless it is set `off`;
  - a new job is checked at its own full figure (asked, lane, learned or 2 GB a core);
  - at most one job goes in per poll (2 s);
  - the ceiling bounds booked cores, so how many jobs run at once, not how much RAM they use.
  None of these holds a job when nothing else is running, and there is no RAM check while available memory cannot be read (logged).
  RAM free for jobs = smoothed available RAM - `mem_reserve_gb` (auto: a sixteenth of RAM) - what each running job may still grow to.
  A head that does not fit waits as `ram`; with nothing running the head always goes in. Memory is in GB everywhere.
- **Backfill** (`pool set-backfill`, default `safe`): while the head waits on ceiling, cores or RAM, a later job starts only when the head would still
  fit at the moment the running jobs could free it (rule b, no estimate needed). `easy` also starts a job whose lane and kind have at least five
  past runs and should end before that moment (rule a). `off` is the strict line. Each pass checks whether backfilled jobs are what holds the head;
  if so it records `backfill_delay`, logs once, and starts no more backfill until the head is in. A rule-a job that outlives its estimate while the
  head waits strikes its lane and kind: rule b only for the next 10 runs. Load and memory-pressure holds block everyone, as before.
- **A stalled head**: a head that is ready but has not taken its slot within 10 s (a waiter from before an install, running the old rule) is passed
  over; the next ready job may go until the head takes it. Logged once as `passed over`.
- **The wrapper** the door hands back is `__cg=$(cpu-guard enter ...); __cgrc=$?; if [ "$__cgrc" -ge 128 ]; then (exit "$__cgrc"); else eval "$__cg"; fi && CMD`.
  The old `eval "$(...)" && CMD` ran the command when the waiter was killed (SIGKILL leaves the substitution empty and `eval ""` returns 0).
  Now the exit code of `enter` is read first: 128 or more means the waiter was killed or interrupted, so the command does not run and the code is
  passed on. Any other code (a Python traceback is 1, a missing CLI is 127) and an empty answer let the command through, so a broken or missing
  guard never blocks work. `enter` itself still fails open on its own errors by exiting 0. Tested in `sh`, `bash` and `zsh` (`tests/test_wrapper.py`).
