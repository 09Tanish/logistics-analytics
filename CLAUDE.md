# Logistics Analytics: working notes

`README.md` is the entry, `docs/` has the rules of cleaning, quality, KPIs and the cloud copy.

- Only synthetic data enters the repository. `olist-check-repo --all` refuses anything else.
- `tests/test_ci.py` guards the workflow: the cloud copy is loaded only from the base branch, after every check, and never cut short.
- `scripts/ci/provision_database.py` works only on an unused, throwaway server. Never point it at another one.
- `feature/phase-1-foundation` is the base branch. Every merge into it loads the cloud copy.

## Test locally first (since 27 December 2026)
The owner has used up the GitHub minutes of the account and paused hosted checks for all projects. **Until the owner says that they may run again:**
- Start, repeat or trigger no GitHub Actions run. Before every push, read the triggers in `.github/workflows/ci.yml`. If the push would start a run, keep the
  commit here and give the owner a git bundle. Never use `[skip ci]` to get around a check.
- Do not merge, force-push, change billing or branch protection, register runners, or deploy.
- Test with `python ci/local.py ci-local` before a commit, and `ci-full` before you call work finished. Exit code 2 means that something
  was skipped: say so, and never report it as passed.
- Never remove or weaken a test to save time. How it works, and what is not covered: `docs/LOCAL_TESTING.md`.
