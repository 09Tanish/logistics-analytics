# Test on your own machine

| Command | |
| --- | --- |
| `make ci-local` | **Level 1**, before every commit. The quick checks |
| `make ci-full` | **Level 2**, before a merge. Everything that one machine can do |
| `make setup`, `lint`, `test-unit`, `test-integration`, `test-e2e`, `test-security`, `build` | One group, where this project has it |
| `make clean` | Removes `.ci-local/` and what the program started |

**Level 3** is GitHub, and only when the owner allows it. On Windows write `.\make.ps1` instead of `make`. Both call `python ci/local.py`, which needs Python 3.11 or newer.
You also need: Python 3.11, 3.12 and 3.13, Docker, and Google Chrome or Chromium on the path.

| Exit code | Meaning |
| --- | --- |
| 0 | Everything ran and passed |
| 1 | Something failed |
| 2 | Nothing failed, but a test was skipped or a step could not run. **That is not "tested"** |

`.ci-local/report.md` names the exact commit, uncommitted changes, and the passed and skipped tests of every step.
Each step gets its own new database with a random password or none, reachable from this machine only. Steps do not see your keys or addresses.

## What runs
| Step | Group | Level |
| --- | --- | --- |
| Tests of the local runner | `test-unit` | 1 and 2 |
| Lint, format and repository guard | `lint` | 1 and 2 |
| Types | `typecheck` | 1 and 2 |
| Unit tests with Python 3.11 | `test-unit` | 1 and 2 |
| Unit tests with Python 3.12 | `test-unit` | 2 |
| Unit tests with Python 3.13 | `test-unit` | 2 |
| Known vulnerabilities of the packages | `test-security` | 2 |
| Database tests with MySQL 8.0 | `test-integration` | 2 |
| Database tests with MySQL 8.4 | `test-integration` | 2 |
| Database tests with TiDB 7.5 | `test-integration` | 2 |
| Database tests with TiDB 8.5 | `test-integration` | 2 |

## Not covered here
- `windows`: needs Windows. Run `scripts\\windows\\setup_dev.ps1` there, then the unit tests.
- `container`: builds the development container with the Dev Container CLI.
- `powerbi.yml`: opens the report in Power BI Desktop, which exists for Windows only. It runs only for changes of that part.
- `secret-access` and `cloud`: only GitHub has the passwords of the cloud copy. Never repeat them on your own machine.

## On GitHub
The repository is public, so its runs cost no minutes of the account. In December they would have been 547 minutes (measured from 28 runs, each job rounded up). A push to `cloud/**` with an open pull request started every check twice. Without that trigger the same month would have been 393 minutes (replayed), 28% less. No job, version or database was removed. **Not yet run on GitHub.**

**Still needs a check there:** One run of the changed workflow for a pull request, with all jobs, and one on the base branch after the merge. The last one also loads the cloud copy with synthetic data, as every merge does.

## Results of 27 December 2026
On a Linux machine, commit `411d7e5` (the base branch with its merged pull requests) with the steps for the data analysis added:

| Check | Result |
| --- | --- |
| Lint, format, repository guard, types | Passed |
| Unit tests with Python 3.11, 3.12 and 3.13, Chrome included | 895 passed in each |
| MySQL 8.0, MySQL 8.4, TiDB 7.5 | 101 tests passed in each, none skipped. Dashboard and data analysis checked too |
| TiDB 8.5 | 100 passed. One fails as expected, a difference of that database that the project has recorded |
| Known vulnerabilities | **Failed: one in `pillow` 13.0.0, [CVE-2026-137940](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9)** |

`pillow` came with the data analysis, through matplotlib. No corrected version exists yet. A crafted picture can crash a program that divides pictures with `ImageMath`. This project does not use that and reads no pictures from outside. The check stays red on purpose, so `make ci-full` ends with 1 until `pillow` is updated. To accept the finding until then is the owner's decision.
