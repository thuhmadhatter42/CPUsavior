# CLAUDE.md — CPUsavior (code; the door is still `cpu-guard`)

Code for CPU Savior (was CPU Guard): one machine-wide door every heavy job waits at (CLI `cpu-guard`, hook `cpu-guard-door`, data `~/.cpu-guard/`; those names stay), plus the menu-bar app `CPU Savior.app`.
Owned by the vault folder `~/goat-arc/obsidian-vault/goat-mind/10-dev/CPUsavior/`
(rules, plan, PICKUP live there; read its `PLAN-cpu-guard.md` before any change).

- Installed copies: `~/.claude/scripts/cpu-guard`, `~/.claude/hooks/cpu-guard-door` (via `install.sh`,
  then `~/.claude/scripts/sync-claude-setup.sh`). Edit here, never the installed copies.
- Never pause, stop or kill a job. Tests use `CPU_GUARD_HOME` scratch, never the live `~/.cpu-guard/`.
- Worktrees live beside this checkout in `~/dev/CPUsavior/`, never in `~` or `~/dev`.
- House kit: `~/dev/house-kit/SOP.md`. Version = `VERSION`, tag `cpu-guard-<version>`.
- Shipping: `app/build-pkg.sh` (Developer ID signed .pkg, output on `/Volumes/MBP 2026/10-dev/CPUsavior-build`), `app/scripts/notarize.sh`, then `app/scripts/publish.sh` (the one owner of putting a version on GitHub = the Sparkle feed; `--dry-run` first). Order: bump VERSION, commit, tag `cpu-guard-<version>`, push main + tag, `build-pkg.sh` FROM THAT COMMIT (build number = commit count; publish.sh refuses a pkg from another commit), `publish.sh --dry-run`, then `publish.sh`. Feed URL, Sparkle account and public key live in `app/scripts/release.conf` only. The private key is in the login keychain (account `cpusavior`), never in the repo. The app bundles this repo's CLI/hook/install scripts (`Contents/Resources/claude-connect/`); change them here, never in the app.
