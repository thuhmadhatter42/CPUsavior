# CLAUDE.md — CPUsavior (code; the door is still `cpu-guard`)

Code for CPU Savior (was CPU Guard): one machine-wide door every heavy job waits at (CLI `cpu-guard`, hook `cpu-guard-door`, data `~/.cpu-guard/`; those names stay), plus the menu-bar app `CPU Savior.app`.
Owned by the vault folder `~/goat-arc/obsidian-vault/goat-mind/10-dev/CPUsavior/`
(rules, plan, PICKUP live there; read its `PLAN-cpu-guard.md` before any change).

- Installed copies: `~/.claude/scripts/cpu-guard`, `~/.claude/hooks/cpu-guard-door` (via `install.sh`,
  then `~/.claude/scripts/sync-claude-setup.sh`). Edit here, never the installed copies.
- Never pause, stop or kill a job. Tests use `CPU_GUARD_HOME` scratch, never the live `~/.cpu-guard/`.
- Worktrees live beside this checkout in `~/dev/CPUsavior/`, never in `~` or `~/dev`.
- House kit: `~/dev/house-kit/SOP.md`. Version = `VERSION`, tag `cpu-guard-<version>`.
- Shipping: `app/build-pkg.sh` (unsigned .pkg, output on `/Volumes/J2023/10-dev/CPUsavior-build`). The app bundles this repo's CLI/hook/install scripts (`Contents/Resources/claude-connect/`); change them here, never in the app.
