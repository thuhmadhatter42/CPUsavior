---
author: J
title: CPU Savior — goatdapps listing (paste-ready)
date_created: 2026-12-08
status: draft, not published
---
# CPU Savior on goatdapps.com — listing

Prepared 2026-12-08 for J's go. **Nothing is uploaded.** Format follows `goat-sync/active-ideas/goatd-apps/jollector-listing.md`.
Decisions (J, 2026-12-08 20:23-20:32): shown name "CPU Savior", goes on goatdapps.com for friends.
J, 2026-12-22: signed with Developer ID and notarized by Apple, from 0.1.10 on (0.1.9 and older are not).

## Listing fields (the `goatd.mjs app create` fields, same as the admin form)

| Field | Value |
|---|---|
| name | CPU Savior |
| slug | cpu-savior |
| type | mac |
| tagline | A door that makes Claude Code builds wait in line. |
| description | See "Description" below. |
| works_on | macOS 12 or newer, Intel and Apple silicon. Needs Claude Code, and Python 3 (macOS offers to install it the first time it is needed). |
| permissions | See "Permissions" below. |
| made_by | J |
| install_command | (blank — Mac apps use the download button) |
| status | **draft** until J says live |
| version number | 0.1.14 |
| version notes | First public release. Menu-bar window onto the CPU door; see which Claude session is using your CPU; one-click Connect to Claude Code. |
| file | `CPU Savior-0.1.14.pkg` (signed and notarized: `app/build-pkg.sh`, then `app/scripts/notarize.sh`; lives in `/Volumes/MBP 2026/10-dev/CPUsavior-build/`) |
| icon | "Six of Eight" (J's pick 2026-12-08 21:26), built into the app; upload `design/icon/final/cpusavior-mac.png` (1024) |
| screenshots | The popover with a few lanes, and the Connect card. Made from the fake CLI (`app/Tests/fake-cpu-guard`) so no real project names show. |

Tagline length: 50 characters (limit 60).

### Description

If you run several Claude Code sessions at once, they can all start a build at the same moment and bury your Mac: fans roar, everything crawls. CPU Savior puts a door in front of those builds. Each project gets a lane with a number of CPU cores you choose. If the Mac is full, the next build waits in line and starts when there is room. The door sizes itself to your Mac: it looks at the cores and memory that are free right now before it lets the next build in. Nothing that is already running is ever paused or stopped; the door only decides who goes in next.

The app lives in your menu bar and shows how many cores are in use, what is running, who is waiting and why. You can change a lane's cores and priority, close a lane's door, or change how many cores the door hands out in total. Changes apply to the next build that starts.

It also shows each Claude Code session and everything it started, with the cores and memory it is using. A session that uses more than its share outside the line turns amber and says what is doing it ("80 Google Chrome, 7.4 cores"); one click on Gate this makes that kind of job wait in line from then on.

The first time you open it, a card in the window offers "Connect to Claude Code". One click installs a small helper into Claude Code (it needs no password and you can undo it with "Disconnect from Claude Code" in the menu). Until you click it, the app only looks.

### Permissions

CPU Savior goes online for two things only: it checks GitHub for a new version of itself, and if you link a second Mac it talks to that Mac over ssh. It reads and writes only these places, and the first three only after you click Connect to Claude Code:

- `~/.claude/settings.json`: adds one entry (a "PreToolUse" hook for Bash). A backup copy is saved in `~/.claude/archive/` first. Disconnect removes the entry again.
- `~/.claude/scripts/cpu-guard` and `~/.claude/scripts/cpu-guard-lib/`: the helper command.
- `~/.claude/hooks/cpu-guard-door` and `cpu-guard-door.py`: the hook that sends heavy commands (make, xcodebuild, swift build, cargo build and similar) to the door.
- `~/.cpu-guard/`: its lanes, line, and logs. Kept when you disconnect.
- `~/Library/Logs/CPU Savior/` and its own preferences file.

To show which session started what, it reads the list of running processes on your Mac, the same list Activity Monitor shows. That list never leaves your Mac.

Disconnect and Uninstall move files to the Trash; they never delete outright.

Claims to re-check before going live: "goes online for two things only" is from reading the source, not from a packet capture. The version notes say "First public release": check them against the GitHub release list. The .pkg was installed on J's MacBook (0.1.10 and 0.1.11, 2026-12-22).

## CLI (needs `~/.goatd/publisher.key` — J makes it in the browser)

```
node ~/.goatd/goatd.mjs me
node ~/.goatd/goatd.mjs app create --name "CPU Savior" --slug cpu-savior --type mac --status draft \
  --tagline "A door that makes Claude Code builds wait in line." \
  --description "<description above>" \
  --works-on "macOS 12 or newer, Intel and Apple silicon. Needs Claude Code, and Python 3 (macOS offers to install it the first time it is needed)." \
  --permissions "<permissions above>" --made-by "J"
node ~/.goatd/goatd.mjs app release cpu-savior --file "/Volumes/MBP 2026/10-dev/CPUsavior-build/CPU Savior-0.1.14.pkg" --version 0.1.14 \
  --notes "First public release. Menu-bar window onto the CPU door; see which Claude session is using your CPU; one-click Connect to Claude Code." --draft
# only on J's yes:
node ~/.goatd/goatd.mjs app update cpu-savior --status live
```

## Install steps (paste into the store page, under Download)

**From version 0.1.10, CPU Savior is signed with an Apple Developer ID and notarized by Apple.**

1. Download `CPU Savior-0.1.14.pkg` and double-click it.
2. The installer opens. Click **Continue**, then **Install**, and type your password when it asks. It puts "CPU Savior" in your Applications folder.
3. Open **CPU Savior** from Applications.
4. A small number such as 4/8 appears in your menu bar, at the top right. Click it. If you use Claude Code, click **Connect to Claude Code** on the card.

To remove it later: click the menu-bar icon, then the three dots, choose **Disconnect from Claude Code**, then **Uninstall CPU Savior…**.
