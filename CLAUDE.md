# CLAUDE.md — cpu-guard (code)

Code for the CPU Guard: one machine-wide door every heavy job waits at, plus the menu-bar app.
Owned by the vault folder `~/goat-arc/obsidian-vault/goat-mind/06-ai/claude-code/cpu-guard/`
(rules, plan, PICKUP live there; read its `PLAN-cpu-guard.md` before any change).

- Installed copies: `~/.claude/scripts/cpu-guard`, `~/.claude/hooks/cpu-guard-door` (via `install.sh`,
  then `~/.claude/scripts/sync-claude-setup.sh`). Edit here, never the installed copies.
- Never pause, stop or kill a job. Tests use `CPU_GUARD_HOME` scratch, never the live `~/.cpu-guard/`.
- Worktrees live beside this checkout in `~/dev/cpu-guard/`, never in `~` or `~/dev`.
- House kit: `~/dev/house-kit/SOP.md`. Version = `VERSION`, tag `cpu-guard-<version>`.
