#!/bin/sh
# Runs every CPU Guard test under each Python found (the newest on PATH, and the 3.9 Sofia has).
# Prints PASS / FAIL per test, exits non-zero on any failure. Scratch lives in tests/tmp (gitignored);
# nothing touches the live ~/.cpu-guard or ~/.claude.
cd "$(dirname "$0")" || exit 1
rc=0
seen=""
for cand in python3 /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
  py=$(command -v "$cand" 2>/dev/null) || continue
  ver=$("$py" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) || continue
  case " $seen " in *" $ver "*) continue ;; esac
  seen="$seen $ver"
  printf '=== python %s (%s) ===\n' "$ver" "$py"
  CPU_GUARD_TEST_PY="$py" "$py" runner.py || rc=1
done
[ "$rc" = 0 ] && echo "ALL PASS" || echo "SOME FAILED"
exit $rc
