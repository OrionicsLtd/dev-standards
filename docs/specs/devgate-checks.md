---
status: built
description: Which checks devgate runs at the end of a turn, found from the repository's own tooling in Python, JS/TS, Go, Rust, Solidity and shell, and which changed files each one sees.
code: [hooks/devgate/detect.py, hooks/devgate/checks.py, hooks/devgate/config.py]
verified: 1302de5
---

# devgate checks

## Goal

When a turn changed code, devgate runs the repository's checks before the turn may
end. It finds them from files already at the repo root for Python, JS/TS, Go,
Rust, Solidity and shell, so the plugin's users get checks in any of these
languages without listing commands in `~/.claude/dev-standards.toml`. Every check
says which changed files it is about, so an edit in one language doesn't re-run
another language's checks.

## Non-goals

- Suppression rules: `noqa`, `type: ignore` and pytest `skip` are checked
  elsewhere in devgate, and only in Python files.
- No detection below the repo root: a monorepo's packages list their checks in
  `dev-standards.toml`.
- No hardhat, Java, Kotlin, C# or other ecosystems; a repo using them lists its
  checks by hand. A hardhat repo still gets its `package.json` scripts.
- Running checks in parallel with each other, the timeout, the fingerprint that
  decides when checks re-run, and how failures are reported.
- Smarter output filtering: `filtered` keeps the lines naming a changed file, even
  where a tool prints its messages on the lines below a file header.

## Interface

`Check` lives in `checks.py`, beside the code that runs it:

```python
@dataclass(frozen=True)
class Check:
    name: str
    cmd: str
    filtered: bool = False
    suffixes: tuple[str, ...] = ()  # changed files this check is about; () = every changed file
```

In the settings file a check may set `suffixes` as a list:

```toml
[["~/Documents/Repos/my-app".devgate.checks]]
name = "eslint"
cmd = "npx eslint {files}"
suffixes = [".ts", ".tsx"]
filtered = true
```

Placeholders in `cmd`, each a whole word:

| Placeholder | Expands to |
| --- | --- |
| `{py}` | the changed `.py` and `.pyi` files |
| `{files}` | the changed files that end with one of the check's `suffixes`, or every changed file when it has none |

`detect(root: Path) -> tuple[Check, ...]` lives in `devgate/detect.py` with its
helpers (`_runner`, `_has`, `_imports`). `detect.py` imports `Check` from
`checks.py`; `config.py` imports both, and `checks.py` imports neither, so there is
no import cycle. It returns the Python checks, then JS/TS, Go, Rust, Solidity and
shell, each group in the order of the tables under R4–R9.

"Changed files" is the list the gate passes to `checks.run`: the files
the session wrote that still exist, relative to the repo root.

## Requirements

**R1. A check runs only for its own files.** `checks.run` returns a
skipped pass without running the command when any of these is empty: the changed
files matching the check's `suffixes` (when it has any), the changed Python files
(when the command holds `{py}`), the `{files}` list (when the command holds
`{files}`). A check without `suffixes` or placeholders always runs.

**R2. `{files}` expands to the check's changed files.** Each `{files}` word in the
command becomes the changed files matching the check's `suffixes` (every changed
file when it has none), in the order given. `{py}` keeps its behaviour, and a
command may use both.

**R3. Exit status 127 means a missing tool.** When a check's command exits 127
(what `sh`, and so npm, pnpm and yarn scripts, return for a command not found),
the result is `missing`, not a failure, with output `<tool> not installed`.
`<tool>` is the first match of `(\S+): (?:command )?not found` in the output
(bash prints `sh: eslint: command not found`, dash `sh: 1: eslint: not found`),
otherwise the command's first word. A tool absent from `PATH` is missing too.

**R4. Python checks come from the root `pyproject.toml` and carry Python
suffixes.** Each detected Python check has `suffixes = (".py", ".pyi")`, so a turn
that changed no Python file runs none of them. Every command starts with the
runner prefix: `uv run --quiet ` when `uv.lock` exists, else `poetry run ` for
`poetry.lock`, else `<root>/.venv/bin/` when that directory exists, else nothing.

| Check | Command | filtered | When |
| --- | --- | --- | --- |
| `ruff`, `ruff-format` | `ruff check --quiet {py}`, `ruff format --check --quiet {py}` | no | `[tool.ruff]`, `ruff.toml` or `.ruff.toml` |
| `pyright` | `pyright` | yes | `[tool.pyright]` or `pyrightconfig.json` |
| `mypy` | `mypy {py}` | yes | `[tool.mypy]`, `mypy.ini` or `.mypy.ini` |
| `pytest` | `pytest -q -x --no-header -p no:cacheprovider` | no | a `pyproject.toml` or `setup.py`, pytest configured (`[tool.pytest]`, `pytest.ini`, `conftest.py` or a `tests` directory), and a runner prefix or `pytest` on `PATH` |

pytest gets ` -n auto` when the project's own environment can import pytest-xdist:
devgate runs `<runner>python -c "import xdist"` in the root and adds the flag only
when it exits 0 within 30 s (`PROBE_TIMEOUT`). Without a runner prefix the probe
is not tried, since the interpreter behind a `pytest` on `PATH` is unknown, and a
probe that cannot start or times out leaves pytest serial.

**R5. JS/TS checks come from `package.json` scripts.** Given a `package.json` at
the root whose `scripts` holds one of these names, devgate adds one check per
row, running `<pm> run <script>` with the first matching name in the row:

| Check | Scripts, first match wins | filtered |
| --- | --- | --- |
| `format` | `format:check`, `fmt:check` | yes |
| `lint` | `lint` | yes |
| `typecheck` | `typecheck`, `type-check` | yes |
| `test` | `test` | no |

`<pm>` is `pnpm` when `pnpm-lock.yaml` exists, else `yarn` for `yarn.lock`, else
`bun` for `bun.lock` or `bun.lockb`, else `npm`. A `test` script containing
`no test specified` (npm's placeholder) adds no check. Every JS check has
`suffixes = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")`. A
`package.json` that is not valid JSON, or whose `scripts` is not a table of
strings, adds no JS checks and doesn't stop the other ecosystems' detection.

**R6. Go checks come from `go.mod`.** Given `go.mod` at the root:

| Check | Command | filtered | When |
| --- | --- | --- | --- |
| `gofmt` | `gofmt -d {files}` | no | always |
| `go-vet` | `go vet ./...` | yes | always |
| `golangci-lint` | `golangci-lint run` | yes | a `.golangci.yml`, `.golangci.yaml`, `.golangci.toml` or `.golangci.json` exists and `golangci-lint` is on `PATH` |
| `go-test` | `go test ./...` | no | always |

All have `suffixes = (".go",)`.

**R7. Rust checks come from `Cargo.toml`.** Given `Cargo.toml` at the root:

| Check | Command | filtered |
| --- | --- | --- |
| `cargo-fmt` | `cargo fmt --check` | yes |
| `clippy` | `cargo clippy --quiet -- -D warnings` | yes |
| `cargo-test` | `cargo test --quiet` | no |

All have `suffixes = (".rs",)`.

**R8. Solidity checks come from `foundry.toml`.** Given `foundry.toml` at the
root:

| Check | Command | filtered |
| --- | --- | --- |
| `forge-fmt` | `forge fmt --check {files}` | no |
| `forge-test` | `forge test` | no |

Both have `suffixes = (".sol",)`.

**R9. shellcheck runs when installed.** When `shellcheck` is on `PATH`, devgate
adds `shellcheck` running `shellcheck {files}`, unfiltered, with
`suffixes = (".sh",)`, in any repo.

**R10. Every JS suffix counts as code.** `CODE_SUFFIXES` holds `.mjs`, `.cjs`,
`.mts` and `.cts` beside `.js`, `.jsx`, `.ts` and `.tsx`, so a change to any of
them re-runs the checks and counts toward review.

**R11. A settings `checks` list still replaces detection, and may set
`suffixes`.** Given `checks` in the user's settings for the repo, detection adds
nothing; each entry may give `suffixes` as a list of strings, which the check
holds as a tuple. An entry whose `suffixes` is not a list of strings raises
`ValueError`, which the CLI turns into fail-open with the error on stderr.

## Acceptance tests

Unit tests build the repo layout in `tmp_path`; integration tests go through
`run_devgate.py stop` like the rest of `test_gate.py`. Tools that may not be
installed are replaced by scripts on a `PATH` the test sets. Every
`test_detect.py` test runs with `PATH` pinned to an empty directory by an autouse
fixture, so a `shellcheck`, `golangci-lint` or `pytest` on the developer's machine
never changes the detected list; a test adds fakes to that directory.

| Req | Test | Level | Input | Expected |
| --- | --- | --- | --- | --- |
| R1 | `test_check_skips_without_its_files` | unit | `Check("c", "false", suffixes=(".go",))`, changed `("a.py",)` | passed, skipped, command not run |
| R1 | `test_check_runs_with_its_files` | unit | same check, changed `("a.py", "b.go")` | not passed (`false` ran) |
| R1 | `test_check_without_suffixes_always_runs` | unit | `Check("c", "false")`, changed `("README.toml",)` | not passed |
| R1 | `test_plain_check_runs_with_no_changed_files` *(added)* | unit | `Check("c", "false")`, changed `()` | runs, not skipped |
| R2 | `test_files_expands_to_matching_changed_files` | unit | `sh -c 'echo "$@"; exit 1' sh {files}`, suffixes `(".ts",)`, changed `("a.py", "b.ts", "c/d.ts")` | output `b.ts c/d.ts` |
| R2 | `test_files_expands_to_matching_changed_files` (no suffixes) | unit | same without suffixes, changed `("a.py", "b.ts")` | output `a.py b.ts` |
| R2 | `test_files_expands_to_matching_changed_files` (`{py}` and `{files}`) | unit | `… {py} {files}`, suffixes `(".sh",)`, changed `("a.py", "x.sh")` | output `a.py x.sh` |
| R1 | `test_check_skips_when_any_list_is_empty` *(added)* | unit | `… {py} {files}`, suffixes `(".sh",)`, changed `("a.py",)`; and changed `("x.sh",)` | skipped both times |
| R2 | `test_settings_files_check_runs_after_its_edit` | integration | settings check `sh -c 'echo "$@"; exit 1' sh {files}`, suffixes `[".ts"]`; session writes `a.ts` and `b.py` | stop blocks, output names `a.ts`, not `b.py` |
| R3 | `test_exit_127_is_a_missing_tool` | unit | scripts printing `sh: eslint: command not found` and `sh: 1: eslint: not found`, exit 127 | missing, output `eslint not installed` both times |
| R3 | `test_missing_script_tool_is_named_not_blocked` | integration | settings check running a script that exits 127 with `sh: eslint: command not found`; session writes `a.ts` | stop asks for `lint` to be named under `Not verified:`; a report naming it passes |
| R3 | `test_exit_127_without_message_names_the_command` *(added)* | unit | script exiting 127 silently | missing, output `<script path> not installed` |
| R3 | `test_other_exit_codes_still_fail` | unit | exit 3 | failed, not missing |
| R4 | `test_python_checks_carry_python_suffixes` | unit | pyproject with ruff, pyright, mypy, pytest; `tests/` | every detected check has `(".py", ".pyi")` |
| R4 | `test_python_checks_skip_after_a_ts_edit` | integration | Python repo with a fake pytest that fails; session writes only `a.ts` | stop passes, no `pytest` failure |
| R4 | `test_pytest_runs_in_parallel_when_the_environment_has_xdist` | unit | `uv.lock`, `tests/`, a fake `uv` whose `import xdist` probe exits 0; and exits 1 | pytest command holds `-n auto`; does not |
| R4 | `test_pytest_on_path_stays_serial` | unit | no runner, a fake `pytest` on `PATH` | no `-n auto` |
| R4 | `test_a_missing_runner_leaves_pytest_serial` *(added)* | unit | `uv.lock` but no `uv` on `PATH` | no `-n auto` |
| R4 | `test_a_probe_past_its_timeout_leaves_pytest_serial` *(added)* | unit | the probe raises `TimeoutExpired` | no `-n auto` |
| R5 | `test_js_scripts_become_checks` | unit | scripts `lint`, `type-check`, `fmt:check`, `test`, `build` | checks `format`, `lint`, `typecheck`, `test` with `npm run fmt:check`, `npm run lint`, `npm run type-check`, `npm run test`; filtered yes, yes, yes, no |
| R5 | `test_first_script_name_wins` *(added)* | unit | both `typecheck` and `type-check` | one `typecheck` check running `typecheck` |
| R5 | `test_package_manager_follows_the_lock_file` | unit | each of `pnpm-lock.yaml`, `yarn.lock`, `bun.lock`, `bun.lockb`, none, and `pnpm-lock.yaml` with `yarn.lock` | `pnpm`, `yarn`, `bun`, `bun`, `npm`, `pnpm` |
| R5 | `test_npm_placeholder_test_is_ignored` | unit | `"test": "echo \"Error: no test specified\" && exit 1"` | no `test` check |
| R5 | `test_unreadable_package_json_adds_nothing` *(added)* | unit | `package.json` = `{`; also `{"scripts": ["lint"]}`; with `go.mod` present | no JS checks; Go checks still detected |
| R5 | `test_no_scripts_no_js_checks` *(added)* | unit | `{"name": "x"}` | no checks |
| R6 | `test_go_module_checks` | unit | `go.mod` | `gofmt`, `go-vet`, `go-test` with the commands and filters above, suffixes `(".go",)` |
| R6 | `test_golangci_lint_needs_config_and_binary` | unit | `.golangci.yml` with and without a fake `golangci-lint` on `PATH`; binary without config | added only with both |
| R6 | `test_golangci_lint_runs_between_vet_and_test` | unit | `go.mod`, `.golangci.yml`, a fake `golangci-lint` on `PATH` | names `gofmt`, `go-vet`, `golangci-lint`, `go-test` in that order |
| R7 | `test_cargo_checks` | unit | `Cargo.toml` | `cargo-fmt`, `clippy`, `cargo-test` as above |
| R8 | `test_foundry_checks` | unit | `foundry.toml` | `forge-fmt`, `forge-test` as above |
| R9 | `test_shellcheck_only_when_installed` | unit | empty repo with and without a fake `shellcheck` on `PATH` | added only with it |
| R5–R9 | `test_detection_order_across_ecosystems` | unit | pyproject with ruff, `package.json` with `lint`, `go.mod`, `Cargo.toml`, `foundry.toml`, fake `shellcheck` | names in order: ruff, ruff-format, lint, gofmt, go-vet, go-test, cargo-fmt, clippy, cargo-test, forge-fmt, forge-test, shellcheck |
| R5–R9 | `test_go_failure_blocks_the_stop` | integration | repo with `go.mod`, fake `go` on `PATH` exiting 1 for `vet`, session writes `a.go` | stop blocks naming `go-vet` |
| R10 | `test_mjs_counts_as_code` | unit | `CODE_SUFFIXES` | contains `.mjs`, `.cjs`, `.mts`, `.cts` |
| R11 | `test_settings_checks_take_suffixes` | unit (config) | settings `checks = [{name="l", cmd="x {files}", suffixes=[".ts"]}]` | `Check("l", "x {files}", False, (".ts",))`, nothing detected |
| R11 | `test_bad_suffixes_raise` *(added)* | unit (config) | `suffixes = ".ts"`; `suffixes = [1]` | `ValueError` |
| R11 | `test_bad_suffixes_fail_open` | integration | same settings through `run_devgate.py stop` | stop not blocked, error on stderr |

Property: for any changed list and suffixes, the expansion of `{files}` is the
sublist of changed files ending in a suffix, order kept
(`test_files_expansion_is_an_ordered_sublist`, a parametrised table: the suite
doesn't use hypothesis).

## Edge cases

- *(added)* No changed file matches any check: every check skips; the stop is not
  blocked by checks. R1.
- *(added)* A Python repo that also has `package.json` with only `build`/`start`
  scripts: Python checks only (`test_a_repo_with_only_build_scripts_keeps_python_checks`). R5.
- *(added)* `package.json` script that starts a watcher (`vitest` with no args, `jest
  --watch`): devgate runs without a TTY, where vitest runs once; `--watch` runs
  until the 300 s timeout and fails with "timed out". Out of scope; the user lists
  the checks instead.
- *(added)* `node_modules` not installed: scripts exit 127 for their binary, so
  the checks are missing, not failed. R3.
- *(added)* `go`, `cargo`, `forge`, a package manager absent from `PATH`: missing,
  like any other absent tool. R3.
- *(added)* A changed file is deleted later in the turn: the gate already drops
  files that no longer exist, so `{files}` never names it.
- *(added)* A changed file outside the module root (e.g. `tools/x.go` in a repo
  whose `go.mod` is at the root): `gofmt -d` checks it; `go vet ./...` covers it
  if it is in the module.
- *(added)* Duplicate lock files: the first in the R5 order wins.
- *(added)* A worktree: detection reads the worktree's own root.
- *(user)* Mixed repos: each check runs only for its own files. R1, R4.
- Concurrent sessions: checks write nothing devgate reads.

## Data and domain

Tool behaviour each requirement rests on, checked by hand with these versions:

| Fact | Command | Result |
| --- | --- | --- |
| `gofmt -l` always exits 0, so it can't gate | `gofmt -l .` on an unformatted file (go 1.27.3) | lists the file, exit 0 |
| `gofmt -d` exits 1 with a diff, 0 when clean | `gofmt -d a.go` before and after `gofmt -w` | 1, then 0 |
| `go vet` exits 1 on a finding | `go vet ./...` with a bad `Printf` | exit 1 |
| `cargo fmt --check` exits 1 when unformatted | scratch crate | exit 1 |
| `cargo clippy` exits 0 on warnings; `-- -D warnings` exits 101 | scratch crate with one warning | 0, then 101 |
| `forge fmt --check <file>` exits 1 when unformatted, 0 after `forge fmt` | scratch foundry project | 1, then 0 |
| npm 11.19, pnpm 12.10, yarn 1.22: a script whose binary is missing exits 127; a script's own exit code passes through | `run lint` / `run fail` (exit 3) | 127 / 3 for all three |

Not checked: `bun` (not installed), `forge test` and `cargo test` exit codes
(standard non-zero on failure), `golangci-lint` and `shellcheck` (not installed);
the tests replace them with fake scripts.

## Wiring

- `hooks/devgate/detect.py`: `detect` and the Python, JS, Go, Rust, Solidity and
  shell detection, including the xdist probe.
- `hooks/devgate/config.py`: `Check.suffixes`, `CODE_SUFFIXES`, `load` turns
  `suffixes` lists into tuples and validates them; imports `detect`.
- `hooks/devgate/checks.py`: `{files}`, skipping by suffix, exit 127.
- `hooks/devgate/tests/`: `test_detect.py`, `test_checks.py`, `test_config.py`,
  `test_gate.py`.
- `docs/quality-gate.md`: the detection table (which tools, per ecosystem, each
  only for its own files, missing tools, pytest's `-n auto`) and the settings
  example's `{files}`, `{py}` and `suffixes`.
- `README.md`: the "Checks before done" bullet that names the tools.
- `docs/specs/README.md`: index row.

## Decisions

| Decision | Settled by | Rests on |
| --- | --- | --- |
| Detect JS/TS, Go, Rust, Solidity and shell | user | the common ecosystems in the user's own repos; the plugin is public |
| Suppression rules stay Python-only | user | split the request; build detection first |
| JS runs the repo's `package.json` scripts, not tools found from configs | user | scripts carry the repo's own flags |
| Each check runs only when its own files changed, including Python's | user | a TS edit shouldn't re-run pytest |
| Toolchain checks are detected from project files and named when missing; standalone linters (golangci-lint, shellcheck) only when on `PATH` | user | a missing linter shouldn't nag every turn |
| Repo root only | user | matches Python detection; monorepos configure |
| `{files}` plus a `suffixes` key, `{py}` kept | user | one mechanism serves detection and settings |
| Tests are detected like pytest | user | a repo drops slow suites in settings |
| clippy runs with `-D warnings`, filtered | user | plain clippy exits 0 on warnings (checked) |
| `gofmt -d {files}` rather than `gofmt -l` | default, stated | `-l` exits 0 (checked) |
| `cargo fmt --check` filtered rather than given files | default, stated | its output names each file on a `Diff in` line; whether `cargo fmt` takes a file list wasn't checked, and `rustfmt` alone doesn't read the crate's edition from `Cargo.toml` (unchecked) |
| Exit 127 is a missing tool | default, stated | npm, pnpm and yarn return it for a missing script binary (checked); treating it as a failure would block every turn before `npm install` |
| Lock-file order pnpm, yarn, bun, npm | default, stated | a repo with two lock files is unusual; the more specific manager wins |
| Detection in `detect.py`, `Check` in `checks.py` | default, stated | detection outgrows the rest of `config.py`, which is about settings; `Check` beside the code that runs it avoids an import cycle |
| pytest runs with `-n auto` only when the project's environment imports xdist | user | xdist is the project's dependency choice; a `pytest` on `PATH` may sit in any interpreter |
| eslint's stylish output keeps only the file header when filtered | default, stated | known limitation; the gate still blocks and names the file |

## Open questions

None.
