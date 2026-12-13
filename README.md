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
`build*.sh` scripts (incl. J Tools `build-slot.sh`).

Headless-browser jobs (incident 2026-12-08 20:37: 10 agents ran `render.py` in parallel, ~80 Chrome
processes, load 366), after an optional `timeout [opts] DURATION` / `gtimeout` prefix:
`python3 …/real-search/…/render.py <url>` (any `python*` or `*/python*`), `search.py google|yandex`
from real-search (the only engines that launch render.py; `search.py` has no render flag), `playwright`
or `npx|pnpm exec playwright` with `test|screenshot|pdf|open|codegen|cr|ff|wk` (not `--version`,
`install`, `--help`), `node` on a script path containing `puppeteer` or `playwright`. A `render.py`
outside real-search, `echo render.py`, `grep playwright file` pass. No -j edits for these.

Plus **custom rules** (`cpu-guard rule add`, below): any command that matches one is gated as kind `custom`
by the same segment logic (first command word, after `nice`, `time`, `cd x &&`, pipes), with no -j edits.

Not gated: `ssh` / `ssh-rc` (the work runs on the other Mac), anything inside quotes or heredoc
text, commands that already carry `cpu-guard enter` / `cpu-guard run`.

The hook does not rewrite the command (a rewrite needs an auto-approve, which is a permission
bypass). It denies it and hands the agent the exact command to send instead:

```
eval "$(~/.claude/scripts/cpu-guard enter --holder $$ --lane Jtools --who 54a32719 --label 'waf build')" && ./waf build -j"$CPU_GUARD_JOBS"
```

`enter` waits in line, then prints `export` lines and an `EXIT` trap that gives the slot back when
the agent's shell ends. The deny text also says how many are ahead; with one or more ahead the agent
is told to use `run_in_background: true`. Once the gated command is sent the agent is in line and
must not retry.

## Lanes, cores, priority

- **Pool** = cores the guard hands out. Default is calculated from the Mac: the smaller of logical
  CPUs and floor(RAM in GB / 2) (MBP 10 threads, 32 GB = 10; Sofia 24 threads, 64 GB = 24), read with
  `sysctl hw.logicalcpu hw.memsize`. If either cannot be read the CLI says so (and `enter` fails open,
  logged); it never guesses a number.
  `cpu-guard pool set N` sets it by hand, `cpu-guard pool auto` (or `pool set auto`) goes back to the
  calculated value; `status` shows which one is in use (`auto` / `set`).
- **Load gate** (GNU make `-l` semantics): while at least one admitted job is running, the head of the line
  also waits until the 1 minute load average is below logical CPUs + 1 (or until the running jobs finish),
  so load the guard cannot see (browsers, apps) slows admission instead of stacking on top. With nothing
  running the head goes in at any load (lane, door and cores rules still apply), so outside load can never
  starve the line. Nobody behind the head jumps ahead; `status` shows `blocked_by: "load"`.
  Each waiting job's `blocked_by` is one of `lane busy`, `door closed`, `cores`, `load`, or `ready` (nothing holds it: it goes in at
  its next poll). A job behind a blocked head shows the head's reason.
  `cpu-guard pool set-load N` (a number, 1 or more) or `pool set-load auto`.
- **Lane** = one project or agent. Name = git repo name (a worktree or submodule gives its main repo's
  name, a bare `x.git` gives `x`), else the folder name. Read from git's own files (`.git`, `gitdir:`,
  `commondir`), no `git` process, one resolver for `enter`, `run`, the door and `procs`.
  Override with env `CPU_GUARD_LANE` or `CPU_GUARD_LANE=x make`.
  A lane is created with its first job: 4 cores (`status --json` sends it as `default_cores`), `normal`, door `open`.
- **Cores** per lane = what each of its jobs gets (`-j<cores>`, capped at the pool).
- **Priority** `high` / `normal` / `low`. **Door** `open` / `closed` (closed: its jobs wait, the
  running one is untouched).
- **Rule:** one job per lane at a time. Order of service = priority, then arrival. The first waiting
  job whose lane is free is the head; it goes in when free cores >= its lane's cores. If it does
  not fit, nobody behind it jumps ahead. Dead holders and waiters (`kill -0`) are cleared on every
  pass. Setting changes apply to the next admission only.
- Parallelism is held to the lane's cores: env (`MAKEFLAGS`, `JOBS`, `CMAKE_BUILD_PARALLEL_LEVEL`,
  `CARGO_BUILD_JOBS`, `CPU_GUARD_JOBS`), explicit `-jN` / `--jobs N` rewritten, and
  `xcodebuild -jobs`, `swift build|test -j`, `ninja -j` added where the tool ignores the env. Tools
  with no knob (npm build, test runners) still count the lane's cores.

## CLI

```
cpu-guard enter [--lane L] [--who S] [--label T] [--holder PID]   wait, then print exports + trap
cpu-guard leave [--ticket T]                                      give the slot back
cpu-guard run [--lane L] -- CMD ...                               wait, run, give back, pass the exit code on
cpu-guard status [--json]                                         pool, lanes, running, line, log paths
cpu-guard lane set L [--cores N] [--priority high|normal|low] [--door open|closed]
cpu-guard lane rm L
cpu-guard pool set N|auto                                         cores the guard hands out (auto = calculated)
cpu-guard pool auto                                               back to the calculated pool
cpu-guard pool set-load N|auto                                    load the head waits under while a job runs (auto = logical CPUs + 1)
cpu-guard procs [--json]                                          every process linked to the agent that started it
cpu-guard rule add --comm NAME | --match GLOB [--label T]         gate one more command
cpu-guard rule ls [--json]  |  rule rm ID
cpu-guard --help | --version
```

### procs: who is using the CPU

`cpu-guard procs [--json]` is one read-only snapshot (it moves, pauses and stops nothing; it writes
nothing; no sudo). Every process is attributed to the nearest `claude` process above it (one agent =
one Claude Code session; the Chrome native host is not a session). Per agent: folder (its cwd, one
`lsof` call), lane (same derivation as the door), CPU % summed, memory, process count, `gated_cpu`
(inside an admitted job: the job's recorded pids and everything below them) and `ungated_cpu`, and `top`:
its biggest process groups outside the line, each with `kind` / `gate_rule` from the door's own classifier
(`builtin:make`, `builtin:browser`, `custom:r-1`, or null = the door would not gate it). `other` = the
biggest processes that belong to no agent. Schema: `docs/procs-schema.json` (sample `docs/procs-sample.json`).
It takes about 0.2 s. On any failure it still exits 0 and prints `{"error": "..."}` and logs the cause, so a
poller never crashes. The app suggests gating a runaway group with `rule add --comm <name>` (never a `kind`
`agent-runtime` group: Claude Code itself); nothing is gated until J says so.

### rule: gate more than the built-in list

`rule add --comm ffmpeg` gates every command whose program is `ffmpeg`; `rule add --match '*render-all*'`
gates every command whose command line matches the glob (a glob with no `*?[` means "contains").
Rules live in `config.json` under `rules` (the CLI is the only writer; the same rule twice is one rule;
ids `r-1`, `r-2` are never reused). The door reads them on every Bash call. A malformed rule, a `rules`
that is not a list, or an unreadable `config.json` is skipped and logged to `door-errors.log` (at most
once every 5 minutes): custom rules are off, the built-in list still gates (the door fails open for what
it cannot read). The CLI treats a `rules` that is not a list as a corrupt file (below); a malformed entry
is skipped by `rule ls` and never answers for `rule add`.

- `status --json` is frozen in `docs/status-schema.json` (sample: `docs/status-sample.json`).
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
  other signal, ever; the only `kill` calls are `kill -0` liveness probes.
- Waiters poll every 2 s (env `CPU_GUARD_POLL` for tests) and use no CPU between polls.

## Data and logs

All under `~/.cpu-guard/` (env `CPU_GUARD_HOME`): `config.json` (pool, load limit, lanes, rules), `state.json`
(running + line), `lock`. Only the CLI writes them, under `flock`, atomically. Each file is checked whole
when read: not JSON, or a value of the wrong kind (a lane's cores, priority or door, the pool, the load
limit, `rules` not a list, a running or waiting entry missing a field or with a pid under 2) makes it
corrupt; an absent key is its default. The CLI moves a corrupt file aside as `<name>.corrupt-<time>`
(logged, with why) and starts fresh. `procs` and the door never move files: `procs` reports
`{"error"}` when any source (`ps`, `lsof`, `state.json`, `config.json`, the door's classifier) cannot be
read, never half a picture; the door still gates the command and leaves the file for the CLI.

Logs (house-kit `houselog.py`, local time, rotated at 5 MB x 3), `cpu-guard status` prints both paths:

- `~/.cpu-guard/logs/cpu-guard.log`: CLI errors plus one line per event: `queued`, `admit`
  (waited, free cores before), `release` (held for), `cleanup` (dead holder or waiter), `lane set`,
  `pool set`, `load limit set`, `rule added|removed`, `door: gated`.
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

Installed layout: `~/.claude/scripts/cpu-guard`, `~/.claude/scripts/cpu-guard-lib/houselog.py`,
`~/.claude/hooks/cpu-guard-door` (sh launcher) + `cpu-guard-door.py`. Edit in this repo, never the
installed copies. The pieces find each other by layout, no env override: the CLI loads the door from
`../hooks/cpu-guard-door.py` and `houselog.py` from `cpu-guard-lib/` (installed) or `../lib/` (repo, app kit);
the door loads the CLI from `../scripts/cpu-guard` (installed) or `../bin/cpu-guard` (repo, app kit).
`uninstall.sh` needs `python3` like `install.sh`; without it, it changes nothing. Env for tests: `CPU_GUARD_CLAUDE_DIR`, `CPU_GUARD_SETTINGS`, `CPU_GUARD_HOME`,
`CPU_GUARD_TRASH`.

## The app, and shipping it

```
app/build-app.sh          # CPU Savior.app, universal, smoke-tested (output on /Volumes/J2023/10-dev/CPUsavior-build)
app/build-pkg.sh          # that, then an UNSIGNED "CPU Savior-<version>.pkg" for goatdapps.com (installs into /Applications)
```

- `build-pkg.sh` packages nothing from an app that fails the house-kit gate: `app/scripts/release.sh --check-only
  --app-path <app>` (the kit's Release module, copied as is; `app/scripts/release.conf` is this app's). Signing,
  notarizing and the DMG in that script are never run for this app.

- The app carries this repo's CLI, lib, hook, `install.sh`, `uninstall.sh` and `VERSION` in `Contents/Resources/claude-connect/`
  (copied by `build-app.sh`; one source). A friend who installs only the .pkg gets a **Connect to Claude Code** card in the popover
  (and menu items Connect / Disconnect) that runs the bundled `install.sh` / `uninstall.sh` for the current user. No sudo, never
  automatic, every run logged to `~/Library/Logs/CPU Savior/cpu-savior.log`.
- One `VERSION` file drives the app, the kit and the CLI: `build-app.sh` stamps it into the CLI's `__version__`
  (`app/scripts/version.sh cli`). The card shows when the installed `cpu-guard --version` is older than the bundled `VERSION`
  (compared as dotted numbers) or missing.
- Not signed, not notarized (J, 2026-12-08). Store text and the "Open Anyway" steps: `docs/store-listing.md`.

**Updates (Sparkle 2, from GitHub Releases).** The app's *Check for Updates…* and its daily silent check read
`https://github.com/thuhmadhatter42/CPUsavior/releases/latest/download/appcast.xml`. Each release `cpu-guard-<version>` carries
two assets: `appcast.xml` (one item) and `CPU-Savior-<version>.pkg` (byte-identical to the store's `CPU Savior-<version>.pkg`;
the name has no space because GitHub renames spaces, and the enclosure URL must be the URL GitHub serves). The feed, Sparkle
account (`cpusavior`) and public key are in `app/scripts/release.conf`; `build-app.sh` writes them into Info.plist.
The EdDSA private key lives in the login keychain only. Sparkle's EdDSA signature is the trust; the app stays unsigned.

```
git tag cpu-guard-<version> && git push origin main cpu-guard-<version>    # the version is committed and tagged first
app/build-pkg.sh                       # from THAT commit: the app's build number is the commit count
app/scripts/publish.sh --dry-run       # checks + signs + writes the appcast, no GitHub write
app/scripts/publish.sh                 # draft release -> checks names/sizes/digests -> latest -> both URLs must answer 200
```

- `publish.sh` refuses: a dirty tree; HEAD not at the tag, or the tag not on origin; a pkg that is another version, was built from
  another commit, or whose app lacks this feed/key; a keychain key that is not the one the app embeds; a missing What's New
  section; a release that already exists with anything but this exact pkg. Every step and failure is logged to
  `$CPU_GUARD_BUILD/logs/publish-<version>.log`. Tests: `tests/test_publish_sh.py` (stand-ins for gh, curl and the keychain tools).
- Sparkle's `generate_appcast` does not do `.pkg` ("does not support package-based (.pkg) updates"); `publish.sh` signs with
  `sign_update` and writes the item. An update asks for the Mac's admin password (Sparkle runs `installer -pkg` as root).
- A copy installed by this .pkg updates; a copy dragged into a folder (its Autoupdate helper owned by a user, not root) is
  refused by Sparkle for package updates (`Autoupdate/SUInstaller.m`). Install from the .pkg.

## The app's session map

Signal path:

```
Ticker (CPUGuardApp.swift; every 1, 2 or 5 s from AppPrefs)
  -> GuardModel.refresh -> GuardCLI -> Runner -> cpu-guard status --json -> GuardStatus
  -> MachineModel.sample -> MachineReader (host_statistics CPU ticks, host_statistics64 VM, sysctl vm.swapusage and
     kern.memorystatus_vm_pressure_level, getifaddrs byte counters) -> CPULoad / MemoryStats / NetRate
AgentsModel (own 3 s clock) -> cpu-guard procs --json -> ProcsSnapshot -> HotTracker
GuardStatus + ProcsSnapshot -> WorkRows.build (one row per lane: its running job, its waiting jobs, its agents;
  idle lanes go to Lanes and pool) -> PopoverView (Header, RingsStrip, GuardStrip, WorkRowView or LanesPanel, Footer)
LaneControls / PoolRow -> GuardModel.setCores|setPriority|setDoor|setPool -> cpu-guard lane set | pool set|auto -> read back
Customize sheet (CustomizeTable areas, CustomizePanes previews and extras) -> CustomizeStore (UserDefaults) -> every view
  behaviour.login -> LoginItem (SMAppService.mainApp, macOS 13+)
every failure -> AppLog -> Report attaches the log
```

| group | file | block | one job |
|---|---|---|---|
| routing | `CPUGuardApp.swift` | `AppDelegate`, `Ticker` | start the models; one timer drives the guard read and the machine sample at the chosen rate |
| routing | `CPUGuardApp.swift` | `StatusLabel` | menu bar face: CPU percent and cores in use, each a Display switch |
| machine | `MachineStats.swift` | `MachineReader` | the only block that calls host_statistics, sysctl and getifaddrs |
| machine | `MachineStats.swift` | `CPULoad.between`, `MemoryStats.make`, `NetRate.between`, `MachineText` | ticks to shares, VM pages to Activity Monitor's split, 32-bit counters to rates (wrap-safe), abbreviated text |
| machine | `MachineModel.swift` | `MachineModel` | keep the last readings; log each source's failure once and its recovery |
| rows | `WorkRows.swift` | `WorkRows.build` | status + agents -> one row per lane, idle lanes apart |
| rows | `WorkRows.swift` | `WorkRows.changedSinceStart` | a running job's cores differ from what its lane would give now (lane cores capped at the pool) |
| view | `PopoverView.swift` | `PopoverView`, `Header`, `GuardStrip`, `Footer`, `PresetChips` | the popover's frame, 380 pt, Axiom layout |
| view | `Rings.swift` | `RingsStrip`, `RingGauge`, `MemoryDetail`, `CPUDetail`, `NetworkDetail`, `HoverCard` | the three rings, their hover details, the one hover mechanism |
| view | `WorkRowView.swift` | `WorkRowView`, `LaneControls`, `CoreStepper`, `PriorityMenu`, `DoorButton`, `ChangedBadge`, `LanesPanel`, `PoolRow` | one lane's row with its settings on it; idle lanes and the pool behind the footer |
| view | `AgentsView.swift` | `AgentDetails`, `HotBadge`, `OtherRow`, `StaleNote`, `PoolAutoButton` | an agent's process groups and Gate this; busy processes no agent started |
| look | `Look.swift` | `Look` | the Axiom palette, type helpers and the one pill shape |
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

The app's own tests: `cd app && swift test` (or `app/build-app.sh --test`); they run the real `install.sh` / `uninstall.sh` against a temp folder.

Python 3.9+, stdlib only. Version: `VERSION`; tag `cpu-guard-<version>`.
