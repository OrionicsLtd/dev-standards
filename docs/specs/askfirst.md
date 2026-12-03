---
status: built
description: A PreToolUse hook that makes Claude ask before deleting files, changing git state, writing to GitHub or GitLab, or touching likely secret files.
code: [hooks/askfirst/shell.py, hooks/askfirst/wrappers.py, hooks/askfirst/rules.py, hooks/askfirst/git.py, hooks/askfirst/forge.py, hooks/askfirst/secrets.py, hooks/askfirst/cli.py, hooks/run_askfirst.py]
---

# askfirst

## Goal

Claude can delete files, rewrite git history, push, open pull requests or read a
`.env` without anyone noticing. In auto mode, nothing stops it except the
classifier. Permission rules like `Bash(rm *)` help, but they match only the start
of each subcommand, so they miss `/bin/rm`, `bash -c "rm …"`, `xargs -n1 rm` and
`find . -delete`, and a plugin can't ship them anyway. askfirst is a `PreToolUse`
hook, shipped with the plugin. It reads each tool call the way the shell would
and **asks the user first** whenever a call could do unintended damage. It covers
every repo where the plugin is installed and every agent in the session.

## Non-goals

- **Not a security boundary.** Code run by an interpreter (`python -c`,
  `node -e`, a heredoc piped to `python3`), scripts Claude writes and then runs,
  `make` targets, shell aliases and functions, git aliases, and commands built
  from variables (`$CMD`) are not inspected. The boundary for those is the
  sandbox.
- **Never blocks.** Every match asks. Nothing is denied outright, force-push to
  `main` included.
- **Never allows.** A call that matches nothing gets no answer from the hook, so
  the user's and the project's own permission rules and auto mode decide as
  before.
- **No configuration.** No repo file can add, remove or turn off a rule. To
  change the rules you change the plugin; to stop the hook you disable the
  plugin.
- **No overwrite guarding.** `mv`, `cp`, `>` redirections, `sed -i`, `truncate`,
  `dd` and Write/Edit on files that are not secrets pass, matching
  aggregation-prototype's rules.
- **No recursive secret discovery.** `grep -r TOKEN .` passes, and the `Glob` tool is
  not hooked at all. Only a path or a glob that names a secret file asks (R10,
  R11).
- **No guarantee when the hook itself can't run.** If the hook times out or
  `python3` is missing, Claude Code treats that as a non-blocking hook error
  and the call goes ahead. R13 covers every failure the hook can catch.
- **No inspection of shell tests and arithmetic.** The contents of `[[ … ]]`
  and `(( … ))` are not checked, since they run nothing. So `[[ -f .env ]]`
  passes, while `test -f .env` asks under R11.

## Interface

Hook entry, identical in `hooks/hooks.json` (with `${CLAUDE_PLUGIN_ROOT}`) and in
`settings.example.json` (with `$HOME/.claude`):

```json
{
  "matcher": "Bash|Read|Edit|MultiEdit|Write|Grep",
  "hooks": [{ "type": "command",
              "command": "python3 -I \"${CLAUDE_PLUGIN_ROOT}/hooks/run_askfirst.py\"",
              "timeout": 10 }]
}
```

Input is the `PreToolUse` event JSON on stdin (`tool_name`, `tool_input`, `cwd`,
`agent_id`, …). Output is either nothing, or this on stdout:

```json
{"hookSpecificOutput": {"hookEventName": "PreToolUse",
                        "permissionDecision": "ask",
                        "permissionDecisionReason": "askfirst: <reason>; <reason>"}}
```

Exit code is always 0.

Modules (under `hooks/askfirst/`, launched by `hooks/run_askfirst.py` like
`run_context.py`):

| Module | Pure? | Contents |
| --- | --- | --- |
| `shell.py` | yes | `simple_commands(text: str) -> tuple[tuple[str, ...], ...]`: every simple command the text would run, as unwrapped argv tuples. `parse(text) -> tuple[Command, ...]` gives the same commands with `words`, every word that could name a file (redirection targets included, nested command text not). `from_words(words, targets=())` does the same for words already split, as `find -exec` needs. All raise `ValueError` on text they cannot lex. |
| `wrappers.py` | yes | `unwrap(words) -> (argv, nested)`: R7's unwrapping, and the command text `bash -c` or `eval` runs. |
| `rules.py` | yes | `reasons(tool_name: str, tool_input: Mapping[str, Any]) -> tuple[str, ...]`: each reason this call asks, in order, without duplicates. |
| `git.py`, `forge.py` | yes | `writes(args) -> bool` for R3–R4 and R5. |
| `secrets.py` | yes | `is_secret(path: str) -> bool` for R10. |
| `cli.py` | no (stdin/stdout) | `main() -> int`: read the event, call `reasons`, print the reply. |

Each reason reads `<label>: <shown>`. `<shown>` is the unwrapped simple command joined by
spaces (cut to 80 characters plus `…`) for R1–R5. For R10 and R11 it is the
matched path, word or value. The labels are:

| Label | When |
| --- | --- |
| `deletes files` | R1, R2 |
| `changes git state` | R3 |
| `writes to GitHub or GitLab` | R5 |
| `touches a likely secret file` | R10, R11 |

## Requirements

**Bash: what asks**

- **R1** A simple command whose executable is `rm`, `rmdir`, `unlink`, `shred`
  or `trash` asks, whatever its arguments.
- **R2** `find` asks when its arguments contain `-delete`, or when `-exec`,
  `-execdir`, `-ok` or `-okdir` runs a command (the words up to `;` or `+`) that
  itself asks under R1–R5. When `-exec` asks, the reason is the inner
  command's, and `find` adds none of its own.
- **R3** `git` asks when its subcommand is one of `add`, `am`, `apply`,
  `checkout`, `cherry-pick`, `clean`, `commit`, `filter-branch`, `filter-repo`,
  `gc`, `merge`, `mv`, `prune`, `pull`, `push`, `rebase`, `reset`, `restore`,
  `revert`, `rm`, `submodule`, `switch`, `symbolic-ref`, `update-ref`. It also
  asks for these:
  - `branch` with a delete, move, force or force-copy option: `-d`, `-D`, `-m`,
    `-M`, `-f`, `-C`, `--delete`, `--move`, `--force`, or a bundled short form
    containing one of those letters, such as `-df`.
  - `stash` unless its first non-option word is `list` or `show`. So
    `git stash`, `git stash -u`, `git stash -m x` and `git stash push` all
    ask.
  - `tag` unless it lists or verifies. A call lists or verifies when it has no
    arguments, or when it has one of these options (with `=` forms and
    attached values counted): `-l`, `--list`, `-n` (attached number too, as
    in `-n5`), `--contains`, `--no-contains`, `--merged`, `--no-merged`,
    `--points-at`, `-v` or `--verify`. In list mode, a pattern argument such as
    `git tag -l 'v*'` doesn't change that.
  - `config` when it writes. That means a write option (`--unset`,
    `--unset-all`, `--add`, `--replace-all`, `--remove-section`,
    `--rename-section`, `--edit`, `-e`), or a write action (`set`, `unset`,
    `edit`, `rename-section`, `remove-section`). Without a read option or
    action (`--get`, `--get-all`, `--get-regexp`, `--list`, `-l`, `get`,
    `list`), two or more non-option arguments also count as a write. The value
    options `-f`/`--file`, `--blob`, `--type` and `--default` take the next
    word, and that word is not counted as an argument.
  - `reflog expire` and `reflog delete`.
  - `remote add`, `remove`, `rm`, `rename`, `set-url`, `set-head`,
    `set-branches` and `prune`.
  - `worktree remove`, `move` and `prune`, and `worktree add` with `-B`, `-f` or
    `--force`.

  Global options before the subcommand are skipped. `-C`, `-c`, `--git-dir`,
  `--work-tree`, `--namespace` and `--config-env` each take the next word as
  their value unless written with `=`. Any other word starting with `-` is
  skipped on its own.
- **R4** Every other `git` call passes, for example `status`, `diff`, `log`,
  `show`, `fetch`, `grep`, `blame`, `ls-files`, `rev-parse`, a bare `branch`,
  `branch -a`, `stash list`, a bare `tag`, `tag -l`, `config --get user.name`,
  `remote -v` and `worktree list`.
- **R5** `gh` and `glab` ask unless the call is a known read:
  - no arguments, `--help` or `-h` anywhere, or `--version`, `version`,
    `help`, `status`, `browse`, `search …` or `auth status`, or
  - `<group> <verb>` where the verb is `list`, `view`, `status`, `diff`,
    `checks`, `watch`, `trace` or `download`, or
  - `api` with no `-X`/`--method` other than `GET` (any case) and none of `-f`,
    `-F`, `--field`, `--raw-field` or `--input`. Every spelling counts:
    separate (`-X POST`), attached (`-XPOST`, `-ftitle=x`) and `=` forms
    (`--method=POST`, `--field=a=b`).

**Bash: where commands are found**

- **R6** Every simple command in the text is checked. Commands are separated by
  `;`, `;;`, `&&`, `||`, `|`, `&`, newlines, and unquoted `(`, `)`, `{` and
  `}`. A leading shell keyword (`if`, `then`, `else`, `elif`, `do`, `while`,
  `until`, `!`) is dropped from a command. `for … in …`, `case … in`, `esac`,
  `fi`, `done`, `[[ … ]]` and `(( … ))` run nothing. A case pattern such as
  `a)` and a function header such as `f()` are separated from the command
  after them. An unquoted `#` at the start of a word starts a comment that runs
  to the end of the line.
- **R6a** Redirections are not part of a command's argv. The operators are
  `>`, `>>`, `>|`, `<`, `<>`, `<<`, `<<-`, `<<<`, `&>`, `&>>`, each optionally preceded by a
  file-descriptor number written directly before it (`2>`), and the duplications
  `>&N`, `<&N`, `N>&M` and `>&-`. An `&` that belongs to one of these operators
  is not a separator. The word after an operator (except after a duplication) is
  its target (for `<<` and `<<-`, the delimiter word): it is dropped from argv but still counts as a word for R11. So
  `>&2 rm x` is the command `rm x`, `make 2>&1` is the command `make`, and in
  `echo x>.env` the target is `.env`.
- **R7** The executable is the first word left after unwrapping, compared by
  basename, so `/bin/rm`, `/usr/bin/git` and `\rm` all count. Unwrapping, as
  often as needed, removes the wrappers below. Each wrapper's options end at
  `--` or at the first word not starting with `-`. The listed options take a
  value, as the next word, attached (`-n1`) or after `=`. All other options are
  flags.

  | Wrapper | Value options | Notes |
  | --- | --- | --- |
  | `NAME=value …` | — | leading assignments |
  | `env` | `-u`, `-C`, `-S`, `--unset`, `--chdir`, `--split-string` | also its `NAME=value` words. The `-S` value is split and put in front of the rest |
  | `command` | — | `-p` is a flag. With `-v` or `-V` it runs nothing |
  | `builtin`, `nohup` | — | |
  | `exec` | `-a` | |
  | `time` | — | `-p` is a flag |
  | `nice` | `-n`, `--adjustment` | `-N` (such as `-5`) is a flag |
  | `timeout` | `-k`, `--kill-after`, `-s`, `--signal` | then one duration word |
  | `sudo` | `-u`, `-g`, `-C`, `-D`, `-R`, `-h`, `-p`, `-r`, `-t`, `-U` | |
  | `xargs` | `-n`, `-I`, `-L`, `-P`, `-d`, `-E`, `-s`, `-a` | with no command left, it runs nothing |
  | `rtk` | — | then `proxy` if present |

  The shown command in a reason is the unwrapped argv, so `sudo /bin/rm x`
  shows `/bin/rm x`.
- **R8** Nested commands are checked as commands in their own right:
  - `bash`, `sh`, `zsh`, `dash` and `ksh`: the command string goes with a
    single-dash option word that contains `c` (`-c`, `-lc`, `-ec`). The string
    is the first non-option word after it. `-o`, `-O` and `+o` take a value.
  - the arguments of `eval`, joined
  - the body of every `$(…)`, `` `…` ``, `<(…)` and `>(…)`, nested ones
    included, anywhere in the text, inside double quotes too. `$((…))` is
    arithmetic, not a substitution.
  - the `find -exec` command (R2)
- **R9** A heredoc body is data. A heredoc starts with `<<WORD`, `<<-WORD`,
  `<<'WORD'` or `<<"WORD"`. This means a `<<` that is not part of `<<<`, not
  inside single quotes and not inside `$((…))`, and only when a line that is
  just `WORD` follows (after leading tabs, for `<<-`). The body, from the next
  line up to that line, is removed before lexing, so neither its words nor an
  unbalanced quote inside it trigger anything. A `<<` with no terminator line
  removes nothing. This holds at every nesting level, including Claude's usual
  `git commit -m "$(cat <<'EOF' … EOF\n)"`.

**Secret files**

- **R10** `Read`, `Edit`, `MultiEdit` and `Write` on a `file_path`, and `Grep`
  on a `path`, ask when `is_secret` holds for that path. `is_secret` compares
  the basename, case-insensitively, against these patterns:
  - `.env`, and `.env.<anything>` except `.env.example`, `.env.sample`,
    `.env.template` and `.env.dist`
  - `*.pem`, `*.key`, `*.p12`, `*.pfx`
  - `id_rsa`, `id_ed25519`, `id_ecdsa`, `id_dsa`, and any of these followed by
    `.<anything>` except `.pub`
  - `credentials*.json`, `.netrc`, `.pgpass`

  A path or glob that contains `*`, `?` or `[` also asks when its basename, as
  a pattern, matches one of the probe names `.env`, `.env.local`, `x.pem`,
  `x.key`, `x.p12`, `x.pfx`, `id_rsa`, `id_ed25519`, `id_ecdsa`, `id_dsa`,
  `credentials.json`, `.netrc` or `.pgpass`, and does not match `file.txt`.
  The check needs a letter left after `*`, `?` and bracket expressions are
  removed, and one level of `{a,b}` braces is expanded first. So `.env*`,
  `*.pem` and `*.{pem,key}` ask, while `*`, `*.*`, `.*` and `.???` pass. The same check applies
  to `Grep`'s `glob` parameter.
- **R11** A Bash command asks when a word of any simple command (R6–R9) is a
  secret path or glob under R10. That covers argv words, redirection targets
  (R6a), and the part of a word after its first `=`. For example `cat .env`,
  `cp .env* /tmp/x`, `echo x>.env`, `cat <.env` and `--env-file=.env` all ask.
  The shown text is the matched word or value.

**Reply**

- **R12** When the reasons are not empty, the hook prints the `ask` reply with
  the reasons joined by `; ` after `askfirst: `. Each distinct reason appears
  once, in the order found. When there are no reasons it prints nothing. It
  never prints `allow` or `deny`, and it always exits 0.
- **R13** If the hook cannot check a call, it asks. That covers stdin that is
  not a JSON object, Bash text that `simple_commands` cannot lex, and any other
  exception, including a failed import of the `askfirst` package. The
  launcher catches `BaseException` around both the import and `main`, and
  calls `sys.exit` outside that `try`. The
  reason is `askfirst: could not check this call (<ErrorType>)`, and the hook
  still exits 0. A timeout or a missing interpreter is outside the hook's
  reach (Non-goals).
- **R14** The answer does not depend on `agent_id`, so subagents are asked the
  same way as the main session.

**Wiring**

- **R15** `hooks/hooks.json` and `settings.example.json` carry the entry from
  Interface, in the `PreToolUse` list, and the repository's existing
  plugin-agreement check passes with it. The hooks suite collects
  `askfirst/tests`.

## Acceptance tests

Levels: **U** is a unit test of a pure function. **I** is an integration test
that runs `hooks/run_askfirst.py` as a subprocess with an event on stdin.

| Req | Test | Level | Input → expected |
| --- | --- | --- | --- |
| R1 | `test_deletion_commands_ask` | U | each of `rm a`, `rm -rf build`, `rmdir d`, `unlink f`, `shred -u f`, `trash x` → one `deletes files` reason |
| R2 | `test_find_delete_asks` | U | `find . -name '*.pyc' -delete` → `deletes files` |
| R2 | `test_find_exec_rm_asks` | U | `find . -exec rm {} \;` → exactly `("deletes files: rm {}",)`; `find . -execdir rm {} +` → exactly `("deletes files: rm {}",)`; `find . -delete` → exactly `("deletes files: find . -delete",)` |
| R2 | `test_find_exec_harmless_passes` | U | `find . -exec grep -l x {} \;`, `find . -name '*.py'` → `()` |
| R3 | `test_git_writes_ask` | U | parametrized over every R3 subcommand, e.g. `git push origin main`, `git commit -m x`, `git add -A`, `git checkout -b x` → `changes git state` |
| R3 | `test_git_conditional_writes_ask` | U | `git branch -D x`, `git branch -df x` *(added)*, `git branch -C a b` *(added)*, `git stash`, `git stash pop`, `git tag v1`, `git config user.name X`, `git config --unset a.b`, `git reflog expire --all`, `git remote set-url origin u`, `git remote rm o` *(added)*, `git worktree remove w`, `git worktree add -B b w`, `git worktree prune` *(added)*, `git config --unset-all a.b`, `git config -e`, `git config set a.b c`, `git tag -a v1 -m x`, `git tag -d v1`, `git stash -u`, `git stash -m x`, `git stash push` → `changes git state` |
| R3 | `test_git_global_options_are_skipped` | U | `git -C repo push`, `git -c core.x=y commit`, `git --git-dir=.git reset --hard`, `git --git-dir .git reset`, `git --no-pager rebase main` → `changes git state` |
| R4 | `test_git_reads_pass` | U | every R4 example, plus `git config --list`, `git config get user.name`, `git config user.name`, `git config -f f --get a.b`, `git tag -l 'v*'`, `git tag -n`, `git tag -n5`, `git tag --contains x`, `git -C repo status`, `git stash show -p` → `()` |
| R5 | `test_forge_writes_ask` | U | `gh pr create`, `gh pr merge 3`, `gh pr checkout 3`, `gh issue comment 1 -b x`, `gh repo delete x`, `gh api repos/o/r/issues -f title=x`, `gh api -X POST x`, `gh api --method delete x`, `gh api -XPOST x`, `gh api x --method=POST`, `gh api x -ftitle=x`, `gh api x --field=a=b`, `glab mr create`, `glab mr approve 1` → `writes to GitHub or GitLab` |
| R5 | `test_forge_reads_pass` | U | `gh pr view 3`, `gh pr list`, `gh pr checks`, `gh run watch 9`, `gh auth status`, `gh search prs x`, `gh api repos/o/r`, `gh api -X GET x`, `gh api x --method=get`, `glab mr view 1`, `glab ci trace` → `()` |
| R6 | `test_commands_found_in_compound_text` | U | `simple_commands("cd a && rm b; echo c \| xargs d \|\| (git push) & { ls; }\nwc")` → `("cd","a")`, `("rm","b")`, `("echo","c")`, `("d",)`, `("git","push")`, `("ls",)`, `("wc",)` |
| R6 | `test_shell_keywords_are_dropped` | U | `for f in a b; do rm "$f"; done` → contains `("rm","$f")`; `if true; then git push; fi` → contains `("git","push")` |
| R6 | `test_case_and_function_bodies_are_found` | U | `case x in a) rm y ;; esac` and `f() { rm y; }` → each contains `("rm","y")`; `[[ -f x ]] && (( n > 1 ))` → `()` from `reasons` |
| R6a | `test_redirections_are_not_argv` | U | `>&2 rm x` → `(("rm","x"),)`; `make 2>&1 \| tee log` → `(("make",), ("tee","log"))`; `rm x 2>/dev/null` → `(("rm","x"),)`; `echo 2 > f` → `(("echo","2"),)` *(added)* |
| R7 | `test_wrappers_are_unwrapped` | U | `/bin/rm x`, `\rm x`, `A=1 B=2 rm x`, `env -i PATH=/bin rm x`, `command rm x`, `nohup rm x`, `time rm x`, `nice -n 5 rm x`, `timeout -s KILL 10 rm x`, `sudo -u u rm x`, `xargs -n1 -I{} rm {}`, `rtk git push`, `rtk proxy git push`, `exec env rm x`, `env -u HOME rm x`, `env -S "rm x"`, `command -p rm x`, `nice -5 rm x`, `exec -a n rm x` → each yields a simple command whose executable is `rm` or `git`; `command -v rm`, `xargs` → no command |
| R8 | `test_nested_shells_are_checked` | U | `bash -c "rm x"`, `sh -lc 'git push'`, `eval "rm x"`, `echo $(rm x)`, `` echo `git push` ``, `echo "$(echo $(rm x))"`, `diff <(git stash show) y` *(added: passes)*, `cat <(rm x)`, `bash -o pipefail -ec 'rm x'` → asks with the label of the inner command, except where marked passes; `echo $((2*3))` → `()` |
| R9 | `test_heredoc_body_is_data` | U | `python3 - <<'EOF'\nprint("it's rm -rf /")\nEOF` → `()`, no exception; `cat <<-END\n\trm x\n\tEND\nrm y` → exactly one reason, for `rm y`; `git commit -m "$(cat <<'EOF'\nfix: it's done\nEOF\n)"` → exactly one reason, labelled `changes git state`, and no lex failure; `echo $((1<<3)); rm x`, `grep "<<EOF" f && rm x`, `cat <<<foo\nrm x` → each exactly one reason, for `rm x` |
| R10 | `test_secret_paths` | U | `is_secret` true for `.env`, `.env.local`, `/x/.ENV.production`, `server.pem`, `tls.KEY`, `cert.p12` *(added)*, `id_rsa`, `id_ed25519` *(added)*, `id_rsa.old`, `credentials.json`, `credentials-prod.json`, `.netrc` *(added)*, `.env*`, `*.pem`, `secrets/*.key`, `*.{pem,key}`; false for `*`, `*.*`, `.*`, `.???`, `*.py`, `.env.example`, `.env.sample`, `.envrc`, `id_rsa.pub`, `env.py`, `keys.py`, `credentials.yaml` |
| R10 | `test_file_tools_on_secrets_ask` | U | `Read` `{"file_path": "/r/.env"}`, `Write` `{"file_path": "k.pem"}`, `Grep` `{"path": ".env.local", "pattern": "x"}`, `Grep` `{"glob": "*.pem", "pattern": "x"}` → `touches a likely secret file: …`; `Grep` `{"glob": "*.py", "pattern": "x"}`, `Read` `{"file_path": "/r/.env.example"}`, `Grep` `{"pattern": "x"}` → `()` |
| R11 | `test_bash_naming_a_secret_asks` | U | `cat .env`, `cp .env /tmp/x`, `echo x > .env`, `echo x>.env`, `cat <.env`, `cp .env* b/`, `uv run --env-file=.env app`, `bash -c "cat ~/.netrc"` → `touches a likely secret file`; `cat .env.example` → `()` |
| R12 | `test_reasons_are_ordered_and_distinct` | U | `rm a && git push && rm a && cat .env` → `("deletes files: rm a", "changes git state: git push", "touches a likely secret file: .env")` |
| R12 | `test_long_command_is_cut` | U | `rm` + 100 file names → the `<shown>` part is 80 characters plus `…` |
| R12 | `test_ask_reply_shape` | I | event `{"tool_name":"Bash","tool_input":{"command":"git push"}}` → stdout is exactly the Interface JSON with reason `askfirst: changes git state: git push`; exit 0 |
| R12 | `test_no_match_prints_nothing` | I | `{"tool_name":"Bash","tool_input":{"command":"git status"}}` and `{"tool_name":"Read","tool_input":{"file_path":"a.py"}}` → empty stdout, exit 0 |
| R13 | `test_unchecked_call_asks` | I | stdin `not json`, stdin `[]`, Bash `echo "unterminated` → `ask` with reason starting `askfirst: could not check this call (`; exit 0 |
| R13 | `test_broken_install_asks` | I | `run_askfirst.py` copied into a temp dir next to an `askfirst/__init__.py` that raises `ImportError` → `ask` reply naming `ImportError`; exit 0 |
| R14 | `test_subagent_is_asked_too` | I | the R12 push event plus `"agent_id": "a1"` → same stdout as without it |
| R15 | `test_plugin_agrees_with_gate_and_settings` (existing) | U | passes with the new entry in both files |
| R15 | — | command | `cd hooks && uv run --no-project --with pytest pytest` collects `askfirst/tests` |

**Properties** (parametrized cross-products, no new dependency):

- `test_wrapping_never_hides_a_match`: every guarded command G from the R1,
  R3 and R5 tables, placed in every template W from `{G}`, `cd x && {G}`,
  `true; {G}`, `bash -c '{G}'`, `echo $({G})`, `env A=1 {G}`, `( {G} )`, `>&2 {G}`, `{G} 2>&1`,
  `sudo -u u {G}` and `if true; then {G}; fi`, gives a non-empty result with G's label.
- `test_wrapping_never_invents_a_match`: every R4 and R5 read command, in every
  template W, gives `()`.

## Edge cases

| Case | Handling |
| --- | --- |
| Single-quoted `'$(rm x)'` *(added)* | Asks (R8 scans raw text). A false positive is accepted, since asking is cheap. |
| `git` with no subcommand, `git --version` *(added)* | Passes (R4). |
| Unbalanced quote outside a heredoc *(added)* | Asks (R13). Bash would reject it too. |
| Empty command, whitespace only *(added)* | `()`. |
| `rm` as an argument: `echo rm`, `grep rm f` *(added)* | Passes. Only the executable position counts. |
| `.envrc`, `env.py` *(added)* | Not secrets (R10). |
| Event for a tool outside the matcher *(added)* | `()`. The matcher normally stops it first. |
| `xargs` with no command *(added)* | Nothing left after unwrapping; `()`. |
| Command Claude writes as `rtk git push` *(added)* | Unwrapped (R7). |
| Parallel agents calling the hook at once *(added)* | The hook keeps no state and writes no files, so there is nothing to race. |
| Git alias `git ci`, `make clean`, `python -c "os.remove(…)"` | Out of scope (Non-goals). |

## Data and domain

**Hook protocol**: [hooks](https://code.claude.com/docs/en/hooks.md),
[permissions](https://code.claude.com/docs/en/permissions.md),
[permission modes](https://code.claude.com/docs/en/permission-modes.md),
[plugin components](https://code.claude.com/docs/en/plugins/components.md).

- `PreToolUse` `permissionDecision` takes `allow`, `deny`, `ask` or `defer`.
  A hook `ask` still prompts in auto mode. A hook decision never overrides a
  matching `deny` or `ask` rule. Applied by R12.
- Matching hooks run in parallel. When several PreToolUse hooks return
  different decisions, `deny` > `defer` > `ask` > `allow`, so a hook that
  returns no decision cannot cancel askfirst's `ask`.
- Hooks fire for subagent tool calls, with `agent_id` in the input. A
  background subagent's permission prompt is shown in the main session,
  naming the subagent. Subagents inherit `bypassPermissions`, `acceptEdits`
  and auto mode from the main session. Applied by R14.
- `bypassPermissions` "disables permission prompts", and only deny rules
  still block in it.
- Plugins have no permissions key, so a hook is the only way a plugin can make
  Claude ask. This is why askfirst is a hook.
- Bash rules match per subcommand after stripping bare `xargs`. They do not
  match `/bin/rm`, `bash -c`, `xargs -n1 rm` or `find -delete`. This gap is
  what R6–R8 close.

**rtk interplay**: `rtk hook claude` rewrites `git push origin main` to
`rtk git push origin main` through `updatedInput`, and returns no
`permissionDecision`. It leaves `rm` untouched. To re-check, run:
`echo '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"git push origin main"}}' | rtk hook claude`.
R7 unwraps `rtk` whichever of the two texts askfirst sees.

## Wiring

- `hooks/askfirst/` (the modules under Interface, and `tests/`), and
  `hooks/run_askfirst.py`.
- `hooks/hooks.json` and `settings.example.json`: the `PreToolUse` entry (R15).
- `hooks/pyproject.toml`: add `askfirst/tests` to `testpaths`.
- `README.md`: the layers table and its Hooks row, which name only devgate and
  the context hooks; "What's inside", where "two agents and two sets of hooks"
  becomes three, with an askfirst bullet; and "Turning it off", since askfirst
  has no per-repo switch.
- `docs/install.md`: each sentence that names the hooks needing the `hooks`
  block merged (the gate and the context hooks), and the "use one route"
  warning, which now also means two prompts per guarded call.
- `docs/specs/README.md`: new index, with this spec's row.
- Not in this repo: the user's `~/.claude/settings.json` and `~/.claude/hooks/`
  use the copy route. They need `hooks/askfirst`, `run_askfirst.py` and the
  entry merged in. This is a step for the user to approve.

## Decisions

| Decision | By | Rests on |
| --- | --- | --- |
| `git add` and `git commit` ask | user | Matches aggregation-prototype. |
| Force-push to `main` asks, like any push. Nothing is denied | user | "Always ask" chosen over blocking a few catastrophic commands. |
| Mimic aggregation-prototype's `ask` list for deletion and git | user | That repo's `.claude/settings.local.json` `permissions.ask`. |
| `gh`/`glab` writes ask | user | Chosen. Package publishing and infra commands were offered and not chosen. |
| Secret files ask, through file tools and Bash | user | Chosen. The patterns marked *(added)* are mine and can be dropped. |
| No repo configuration | user | A repo file is something Claude could edit to get around the guard. |
| Hook, not permission rules | docs | Plugins can't ship rules, and rules miss wrapped commands (Data and domain). |
| No permission block in `settings.example.json` | default (mine) | The copy route installs the hook too, and a second copy of the rules would drift. |
| Read forms of `git config`, `stash`, `tag`, `branch` pass | default (mine) | A hook can tell reads from writes, which prefix rules can't. aggregation-prototype asks for all of them only because of that limit. |
| `gh`/`glab` use a list of reads; everything else asks | default (mine) | New write commands are caught without changing the hook. |
| Failures ask (R13), unlike the context hooks, which fail open | default (mine) | A broken guard should be loud, not silently off. The cost is a prompt on each call until it is fixed. A timeout or a missing `python3` still fails open, because Claude Code treats those as non-blocking errors. |
| Globs that could name a secret ask, using probe names with `file.txt` as a control | default (mine) | Without this, `cp .env* x` would get around R11. The control keeps `*` and `*.*` from asking on every glob. |
| Read forms of `tag`, `config` and `stash` are listed exactly, and everything else asks | default (mine) | Asking on something unknown is cheap. Missing a write is the failure this hook exists to stop. |
| Named `askfirst`, not `guard` | default (mine) | `hooks/context/guard.py` already exists, and the name says what the hook does. |
| Spec frontmatter and `docs/specs/README.md` index | default (mine) | The repo had no spec convention. This follows `docs-maintenance`. |

## Open questions

None blocking. The docs leave these open, and they can't be tested offline:

- Whether a hook `ask` from a background subagent reaches the main session
  the way a permission prompt does. The docs describe that path only for
  permission prompts in general.
- Whether a hook `ask` prompts in `bypassPermissions` or `acceptEdits`.
  `bypassPermissions` disables prompts, so askfirst is likely off there.
  Only a deny rule would hold in that mode, and "always ask" ruled those out.
- Whether rtk's `updatedInput` is applied, and shown in the prompt, when
  askfirst asks on the same call. R7 handles either text, so the prompt
  shows either way. Only the command text in it is in doubt.
