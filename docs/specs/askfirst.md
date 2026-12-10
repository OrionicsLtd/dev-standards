---
status: built
description: A PreToolUse hook that makes Claude ask before deleting files, changing git state, writing to GitHub or GitLab, or touching likely secret files.
code: [hooks/askfirst/shell.py, hooks/askfirst/wrappers.py, hooks/askfirst/rules.py, hooks/askfirst/git.py, hooks/askfirst/forge.py, hooks/askfirst/secrets.py, hooks/askfirst/allow.py, hooks/askfirst/cli.py, hooks/run_askfirst.py]
verified: 1302de5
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
- **No repo configuration.** No repo file can add, remove or turn off a rule.
  The one setting is the user's own `~/.claude/dev-standards.toml`, which
  lets named secret files through (R11a–R11c) or turns the hook off for a repo
  (R11d). To change any other rule you change the plugin; to stop the hook
  everywhere you disable the plugin.
- **The switch follows the session, not the paths.** A repo switched off with
  R11d is the one the call's `cwd` is in. A command there that reaches outside
  it (`cd ~/other && rm -rf x`, `cat ~/.ssh/id_rsa`) passes too.
- **No overwrite guarding.** `mv`, `cp`, `>` redirections, `sed -i`, `truncate`,
  `dd` and Write/Edit on files that are not secrets pass, matching the
  permission rules the hook was modelled on.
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
| `rules.py` | yes | `reasons(tool_name: str, tool_input: Mapping[str, Any], allowance: Allowance = NOTHING) -> tuple[str, ...]`: each reason this call asks, in order, without duplicates. |
| `git.py`, `forge.py` | yes | `writes(args) -> bool` for R3–R4 and R5. |
| `secrets.py` | yes | `is_secret(path: str) -> bool` for R10. |
| `allow.py` | yes | `parse(text: str, home: str) -> Settings` for R11a and R11d, raising `ValueError` on bad settings. `Settings(files: frozenset[str] = frozenset(), switches: Mapping[str, bool] = field(default_factory=dict))`, a frozen dataclass: the allowed files, and each repo's `enabled` value keyed by its absolute normalised path. `Settings.resolved(resolve: Callable[[str], str]) -> Settings` maps every switch key through `resolve`. Wherever two keys meet, in `parse` after normalising or in `resolved`, `True` wins. `Settings.enabled(roots: Sequence[str]) -> bool` applies R11d to the repo roots of a call, main checkout first. `Allowance(files: frozenset[str] = frozenset(), home: str = "", cwd: str \| None = None)`, a frozen dataclass whose `covers(path: str) -> bool` applies R11b. `Allowance.for_shell(text: str, commands: Sequence[Command]) -> Allowance`: the same allowance with `cwd` set to where R11b resolves that Bash text's relative paths, or `None`. |
| `cli.py` | no (stdin/stdout, settings file, `git`) | `main() -> int`: read the event and the settings, find the event's repo roots with `git`, resolve the roots and switch keys with `os.path.realpath`, call `reasons`, and when the repo is switched off keep only the reasons whose label (the text before the first `: `) is `rules.SETTINGS`; print the reply. |

Settings, read from `$HOME/.claude/dev-standards.toml` on every call (R11a).
The file is shared with devgate (`docs/quality-gate.md`): each top-level table
is a repo, and each hook reads only its own sub-table.

```toml
["~/Documents/Repos/analytics".askfirst]
allowed_secrets = [".env", "deploy/.env.local"]

["/srv/app".askfirst]
allowed_secrets = ["config/.env"]

["~/Documents/Repos/scratch".askfirst]
enabled = false

["~/Documents/Repos/legacy".devgate]
enabled = false
```

Each reason reads `<label>: <shown>`. `<shown>` is the unwrapped simple command joined by
spaces (cut to 80 characters plus `…`) for R1–R5. For R10 and R11 it is the
matched path, word or value. The labels are:

| Label | When |
| --- | --- |
| `deletes files` | R1, R2 |
| `changes git state` | R3 |
| `writes to GitHub or GitLab` | R5 |
| `touches a likely secret file` | R10, R11 |
| `touches the dev-standards settings` | R11c |
| `could not read ~/.claude/dev-standards.toml (<ErrorType>)` | R11a, without `<shown>` |

## Requirements

**Bash: what asks**

- **R1** A simple command whose executable is `rm`, `rmdir`, `unlink`, `shred`
  or `trash` asks, whatever its arguments.
- **R2** `find` asks when its arguments contain `-delete`, or when `-exec`,
  `-execdir`, `-ok` or `-okdir` runs a command (the words up to `;` or `+`) that
  itself asks under R1–R5. When `-exec` asks, the reason is the inner
  command's, and `find` adds none of its own.
- **R3** `git` asks when its subcommand is one of `am`, `apply`,
  `checkout`, `cherry-pick`, `clean`, `commit`, `filter-branch`, `filter-repo`,
  `gc`, `merge`, `mv`, `prune`, `pull`, `push`, `rebase`, `reset`, `restore`,
  `revert`, `rm`, `submodule`, `switch`, `symbolic-ref`, `update-ref`. It also
  asks for these:
  - `add`, unless it has options and every one before `--` is `-N` or
    `--intent-to-add`.
    Intent-to-add records that a path will be added, never its content, so
    `git add -N f` passes while `git add -N -u`, `git add -Nf x` and
    `git add -- -N` ask.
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
    `git tag -l 'v*'` doesn't change that. A call whose every argument is a
    display option also lists: `--sort`, `--format`, `--column`,
    `--no-column`, `--color`, `--no-color`, `-i`, `--ignore-case` or
    `--omit-empty`, each with its value attached by `=`. Given a tag name,
    git creates the tag, so `git tag --sort=v:refname v2` asks, and so does
    `git tag --sort v:refname`, whose detached value reads as a name.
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
    included, wherever bash would run it: inside double quotes too, but not
    inside single quotes or `$'…'`, after a backslash, or in a comment.
    `<(…)` and `>(…)` count only outside double quotes, and a quoted
    parenthesis does not open or close one. `$$` is the shell's PID, so
    `$$'…'` is a plain single-quoted string. `$((…))` is arithmetic, not a
    substitution, when its body is one parenthesised group, as in
    `$(( (1+2) * 3 ))`; otherwise, as in `$((echo a) ; rm x)`, it is a `$(…)`
    whose body starts with a subshell.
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
  `credentials.json`, `.netrc` or `.pgpass`, and matches neither control name
  `file.txt` nor `file.json`.
  The check needs a letter left after `*`, `?` and bracket expressions are
  removed, and one level of `{a,b}` braces is expanded first. So `.env*`,
  `*.pem`, `*.{pem,key}` and `cred*.json` ask, while `*`, `*.*`, `.*`, `.???`
  and `*.json` pass. The same check applies
  to `Grep`'s `glob` parameter.
- **R11** A Bash command asks when a word of any simple command (R6–R9) is a
  secret path or glob under R10. That covers argv words, redirection targets
  (R6a), and the part of a word after its first `=`. For example `cat .env`,
  `cp .env* /tmp/x`, `echo x>.env`, `cat <.env` and `--env-file=.env` all ask.
  The shown text is the matched word or value.

**Allowed secret files**

- **R11a** The hook reads `$HOME/.claude/dev-standards.toml` on every call.
  Each top-level key is a repo directory and its value a table. A repo's
  `askfirst` sub-table holds `allowed_secrets`, a list of paths relative to
  that repo, and `enabled`, a boolean (R11d); either may be left out. The allowed files are those joined paths, absolute
  and normalised (`a/../b` becomes `b`), with a leading `~/` in the repo
  resolved against `$HOME`; nothing is resolved on disk. Other sub-tables
  belong to other hooks and are not checked here. A missing file allows
  nothing. So do settings that cannot be read or parsed, or that break the
  shape askfirst reads: a top-level value that is not a table, an `askfirst`
  value that is not a table or has a key other than `allowed_secrets` and
  `enabled`, an `enabled` that is not a boolean, an `allowed_secrets` that is
  not a list of strings, an empty or absolute (`/`
  or `~`) entry, or a repo with an `askfirst` table that is not absolute
  after `~/` expansion. A call that then asks for any reason also gets the
  reason `could not read ~/.claude/dev-standards.toml (<ErrorType>)`, and a
  call that would not ask still prints nothing.
- **R11b** A secret path or word under R10 or R11 does not ask when it names
  an allowed file: once resolved and normalised, it equals one exactly, case
  included. A Bash word is read as a whole and, when it holds `=`, as the
  part after its first `=`. It passes when either reading names an allowed
  file, so `ENV_FILE=/r/.env` passes when `/r/.env` is allowed; otherwise it
  asks for the first reading that is a secret. An absolute path is taken as written, `~/…` is resolved against
  `$HOME`, and a relative path against a directory:
  - For file tools, the event's `cwd`.
  - For Bash, the event's `cwd` when no simple command in the text (R6–R9)
    can change directory. A command can when its executable is `cd`, `pushd`
    or `popd`, or a word is `--chdir`, `--directory`, `-execdir` or
    `-okdir`, or starts with `--chdir=`, `--directory=` or `-C`.
  - For Bash, the target of a leading `cd` instead, when the text starts with
    `cd`, one unquoted absolute or `~/` path with no `$`, `*`, `?` or `[`,
    then `&&`, `;` or a newline, and no other command can change directory.

  Otherwise a relative path names nothing, as it does when the event has no
  string `cwd`. A glob, a word holding `$` and `Grep`'s `glob` parameter never
  name an allowed file. Only the secret reason goes: `rm .env` still asks
  with `deletes files`.
- **R11c** `Edit`, `MultiEdit` and `Write` on a `file_path`, and a Bash word
  or the part of a word after its first `=`, ask with
  `touches the dev-standards settings: <path>` when the basename, compared
  case-insensitively and after one level of `{a,b}` braces, is
  `dev-standards.toml` or a glob matching it. A glob that also matches
  `file.toml`, such as `*.toml` or `*`, asks only when it could expand in a
  `.claude` directory: its directory part names one, or resolves to one
  under R11b's rules (so `cd ~/.claude && cp x *.toml` asks), or can't be
  resolved while the text changes into a directory named `.claude`.
  `Read` and `Grep` pass.
  Through Bash a read asks too, since a word can't say whether it is read or
  written.

**Turning askfirst off for a repo**

- **R11d** A call whose repo has `enabled = false` asks only for R11c: the CLI
  drops every reason but those labelled `touches the dev-standards settings`, so
  the settings file stays guarded. A call R13 can't check still asks, since the
  hook can't tell whether it names the settings file. The call's repo roots come
  from one `git rev-parse --path-format=absolute --show-toplevel
  --git-common-dir` in the event's `cwd`, run only when some repo has an
  `enabled` key, with a 2 s timeout: the main checkout (the common git
  directory's parent) and the working tree, which are the same outside a linked
  worktree. The CLI resolves symlinks in each root and each repo key before
  comparing them; when two keys name the same repo with different values,
  whether after `~/` expansion and normalising or after resolving, `true` wins. The worktree's own table wins over the main checkout's; a root
  with no `enabled` key leaves the other's value; with neither, askfirst is on.
  A `cwd` that is missing, not in a repository, or where `git` fails, times out
  or can't start leaves askfirst on, as do settings that can't be used under
  R11a.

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
  Interface, in the `PreToolUse` list, and the repository's plugin-agreement
  check passes with it. The test suite collects `hooks/askfirst/tests`.

## Acceptance tests

Levels: **U** is a unit test of a pure function. **I** is an integration test
that runs `hooks/run_askfirst.py` as a subprocess with an event on stdin and
`HOME` set to a temp dir, so the user's own settings never reach a test.

| Req | Test | Level | Input → expected |
| --- | --- | --- | --- |
| R1 | `test_deletion_commands_ask` | U | each of `rm a`, `rm -rf build`, `rmdir d`, `unlink f`, `shred -u f`, `trash x` → one `deletes files` reason |
| R2 | `test_find_delete_asks` | U | `find . -name '*.pyc' -delete` → `deletes files` |
| R2 | `test_find_exec_rm_asks` | U | `find . -exec rm {} \;` → exactly `("deletes files: rm {}",)`; `find . -execdir rm {} +` → exactly `("deletes files: rm {}",)`; `find . -delete` → exactly `("deletes files: find . -delete",)` |
| R2 | `test_find_exec_harmless_passes` | U | `find . -exec grep -l x {} \;`, `find . -name '*.py'` → `()` |
| R3 | `test_git_writes_ask` | U | parametrized over every R3 subcommand, e.g. `git push origin main`, `git commit -m x`, `git checkout -b x` → `changes git state` |
| R3 | `test_git_conditional_writes_ask` | U | `git add -A`, `git add f`, `git add -N -u`, `git add -N -p`, `git add -Nf x`, `git add -- -N`, `git branch -D x`, `git branch -df x` *(added)*, `git branch -C a b` *(added)*, `git stash`, `git stash pop`, `git tag v1`, `git config user.name X`, `git config --unset a.b`, `git reflog expire --all`, `git remote set-url origin u`, `git remote rm o` *(added)*, `git worktree remove w`, `git worktree add -B b w`, `git worktree prune` *(added)*, `git config --unset-all a.b`, `git config -e`, `git config set a.b c`, `git tag -a v1 -m x`, `git tag -d v1`, `git tag --sort=v:refname v2` *(added)*, `git tag --format=x v3` *(added)*, `git tag --sort v:refname` *(added)*, `git tag --column v11`, `git tag -i v9`, `git tag --omit-empty v10` *(added)*, `git stash -u`, `git stash -m x`, `git stash push` → `changes git state` |
| R3 | `test_git_global_options_are_skipped` | U | `git -C repo push`, `git -c core.x=y commit`, `git --git-dir=.git reset --hard`, `git --git-dir .git reset`, `git --no-pager rebase main` → `changes git state` |
| R4 | `test_git_reads_pass` | U | every R4 example, plus `git config --list`, `git config get user.name`, `git config user.name`, `git config -f f --get a.b`, `git tag -l 'v*'`, `git tag -n`, `git tag -n5`, `git tag --contains x`, `git tag --sort=-v:refname` *(user)*, `git tag --format=%(refname)` *(added)*, `git tag --sort=v:refname --column` *(added)*, `git tag -i`, `git tag --ignore-case`, `git tag --color=never`, `git tag --no-color`, `git tag --no-column`, `git tag --omit-empty` *(added)*, `git -C repo status`, `git stash show -p`, `git add -N f`, `git add --intent-to-add a b`, `git add f -N`, `git add -N -- -f`, `git -C repo add -N f` → `()` |
| R5 | `test_forge_writes_ask` | U | `gh pr create`, `gh pr merge 3`, `gh pr checkout 3`, `gh issue comment 1 -b x`, `gh repo delete x`, `gh api repos/o/r/issues -f title=x`, `gh api -X POST x`, `gh api --method delete x`, `gh api -XPOST x`, `gh api x --method=POST`, `gh api x -ftitle=x`, `gh api x --field=a=b`, `glab mr create`, `glab mr approve 1` → `writes to GitHub or GitLab` |
| R5 | `test_forge_reads_pass` | U | `gh pr view 3`, `gh pr list`, `gh pr checks`, `gh run watch 9`, `gh auth status`, `gh search prs x`, `gh api repos/o/r`, `gh api -X GET x`, `gh api x --method=get`, `glab mr view 1`, `glab ci trace` → `()` |
| R6 | `test_commands_found_in_compound_text` | U | `simple_commands("cd a && rm b; echo c \| xargs d \|\| (git push) & { ls; }\nwc")` → `("cd","a")`, `("rm","b")`, `("echo","c")`, `("d",)`, `("git","push")`, `("ls",)`, `("wc",)` |
| R6 | `test_shell_keywords_are_dropped` | U | `for f in a b; do rm "$f"; done` → contains `("rm","$f")`; `if true; then git push; fi` → contains `("git","push")` |
| R6 | `test_case_and_function_bodies_are_found` | U | `case x in a) rm y ;; esac` and `f() { rm y; }` → each contains `("rm","y")`; `[[ -f x ]] && (( n > 1 ))` → `()` from `reasons` |
| R6a | `test_redirections_are_not_argv` | U | `>&2 rm x` → `(("rm","x"),)`; `make 2>&1 \| tee log` → `(("make",), ("tee","log"))`; `rm x 2>/dev/null` → `(("rm","x"),)`; `echo 2 > f` → `(("echo","2"),)` *(added)* |
| R7 | `test_wrappers_are_unwrapped` | U | `/bin/rm x`, `\rm x`, `A=1 B=2 rm x`, `env -i PATH=/bin rm x`, `command rm x`, `nohup rm x`, `time rm x`, `nice -n 5 rm x`, `timeout -s KILL 10 rm x`, `sudo -u u rm x`, `xargs -n1 -I{} rm {}`, `rtk git push`, `rtk proxy git push`, `exec env rm x`, `env -u HOME rm x`, `env -S "rm x"`, `command -p rm x`, `nice -5 rm x`, `exec -a n rm x` → each yields a simple command whose executable is `rm` or `git`; `command -v rm`, `xargs` → no command |
| R8 | `test_nested_shells_are_checked` | U | `bash -c "rm x"`, `sh -lc 'git push'`, `eval "rm x"`, `echo $(rm x)`, `` echo `git push` ``, `echo "$(echo $(rm x))"`, `diff <(git stash show) y` *(added: passes)*, `cat <(rm x)`, `bash -o pipefail -ec 'rm x'` → asks with the label of the inner command, except where marked passes; `echo $((2*3))` → `()` |
| R8 | `test_quoted_substitution_characters_are_literal` | U | `echo '$(rm x)'`, ``echo '`rm x`'``, `echo '<(rm x)'` → only `echo` with that literal word; ``grep -o '`t_[a-z]*`' f.md \| tr -d '`'`` → the `grep` and `tr` commands; `grep "a<(b" f` → one `grep`; `sed -n "$(grep -n 'f(' a \| cut -d: -f1),+5p" a` and `echo $(grep -c 'a)' f)` → the inner commands, then the outer one |
| R8 | `test_a_quote_bash_does_not_see_hides_no_substitution` | U | `echo "it's $(rm x)"`, ``echo \'`rm x`\'``, `echo $(echo "(" && rm x)`, ``git status # it's\necho `rm x` ``, `echo $'\'' $(rm x) \'`, `echo "$(echo ')' && rm x)"`, `echo $((echo ')' ; echo) ; rm x)`, `echo $((echo a) ; rm x)`, ``echo $$'\' `rm x` 'a'`` → each contains `("rm","x")` |
| R9 | `test_heredoc_body_is_data` | U | `python3 - <<'EOF'\nprint("it's rm -rf /")\nEOF` → `()`, no exception; `cat <<-END\n\trm x\n\tEND\nrm y` → exactly one reason, for `rm y`; `git commit -m "$(cat <<'EOF'\nfix: it's done\nEOF\n)"` → exactly one reason, labelled `changes git state`, and no lex failure; `echo $((1<<3)); rm x`, `grep "<<EOF" f && rm x`, `cat <<<foo\nrm x` → each exactly one reason, for `rm x` |
| R10 | `test_secret_paths` | U | `is_secret` true for `.env`, `.env.local`, `/x/.ENV.production`, `server.pem`, `tls.KEY`, `cert.p12` *(added)*, `id_rsa`, `id_ed25519` *(added)*, `id_rsa.old`, `credentials.json`, `credentials-prod.json`, `.netrc` *(added)*, `.env*`, `*.pem`, `secrets/*.key`, `*.{pem,key}`, `cred*.json` *(added)*, `credentials*.json` *(added)*; false for `*`, `*.*`, `.*`, `.???`, `*.py`, `*.json` *(user)*, `data/*/*.json` *(user)*, `*.{json,yaml}` *(added)*, `.env.example`, `.env.sample`, `.envrc`, `id_rsa.pub`, `env.py`, `keys.py`, `credentials.yaml` |
| R10 | `test_file_tools_on_secrets_ask` | U | `Read` `{"file_path": "/r/.env"}`, `Write` `{"file_path": "k.pem"}`, `Grep` `{"path": ".env.local", "pattern": "x"}`, `Grep` `{"glob": "*.pem", "pattern": "x"}` → `touches a likely secret file: …`; `Grep` `{"glob": "*.py", "pattern": "x"}`, `Read` `{"file_path": "/r/.env.example"}`, `Grep` `{"pattern": "x"}` → `()` |
| R11 | `test_bash_naming_a_secret_asks` | U | `cat .env`, `cp .env /tmp/x`, `echo x > .env`, `echo x>.env`, `cat <.env`, `cp .env* b/`, `uv run --env-file=.env app`, `bash -c "cat ~/.netrc"` → `touches a likely secret file`; `cat .env.example` → `()` |
| R11a | `test_settings_parse` | U | home `/h`, text `["~/r".askfirst]\nallowed_secrets = [".env", "a/../b/.env.local"]\n["/abs".askfirst]\nallowed_secrets = ["x.pem"]\n["/d".devgate]\nenabled = false` → `.files` is `{"/h/r/.env", "/h/r/b/.env.local", "/abs/x.pem"}`; empty text and a devgate-only text → `.files` is `frozenset()`; `["rel".devgate]` *(added: not askfirst's)* → `.files` is `frozenset()` |
| R11d | `test_settings_parse_switches` | U | home `/h`, text `["~/r".askfirst]\nenabled = false\n["/s".askfirst]\nenabled = true\nallowed_secrets = [".env"]` → switches `{"/h/r": False, "/s": True}`, files `{"/s/.env"}`; `["~/r".askfirst]\nenabled = false\n["/h/r".askfirst]\nenabled = true` in either order → switches `{"/h/r": True}` |
| R11d | `test_switch_keys_meeting_keep_askfirst_on` | U | switches `{"/a": False, "/b": True}` resolved with `lambda key: "/r"` → `enabled(("/r", "/r"))` is True |
| R11d | `test_enabled_follows_the_worktree_then_the_repo` | U | switches `{"/m": False, "/w": True}`; roots `("/m", "/m")`, `("/m", "/w")`, `("/m", "/x")`, `("/x", "/x")`, `()`; `{"/m": False}` with `("/m", "/w")`; `{"/m": True, "/w": False}` with `("/m", "/w")` → False, True, False, True, True; False; False |
| R11d | `test_switched_off_repo_lets_guarded_calls_through` | I | git repo in a temp dir, settings `["<repo>".askfirst]\nenabled = false`, cwd a subdirectory: Bash `rm -rf build`, `git push`, `cat .env`, `cd ~/other && rm -rf x` → no output |
| R11d | `test_switched_off_repo_still_guards_the_settings` | I | same repo: Bash `echo x >> ~/.claude/dev-standards.toml` → `ask` with only `touches the dev-standards settings` |
| R11d | `test_switched_off_repo_still_asks_for_unchecked_calls` | I | same repo: Bash `echo "unterminated` → `ask` with `could not check this call` |
| R11d | `test_switch_keyed_through_a_symlink` | I | settings key a symlink to the repo → no output for `rm -rf build` |
| R11d | `test_switched_off_repo_covers_its_worktrees` | I | same settings; the repo has one commit (identity passed with `-c`); cwd a linked worktree of that repo outside it → no output for `rm -rf build` |
| R11d | `test_worktree_switch_overrides_its_repo` | I | as above, plus a table for the worktree with `enabled = true` → `ask` for `rm -rf build` |
| R11d | `test_askfirst_stays_on_outside_the_repo` | I | same settings; cwd another git repo, a repo nested inside the switched-off one, a non-repo temp dir, a missing directory, and an event with no `cwd` → `ask` for `rm -rf build` each time |
| R11d | `test_askfirst_stays_on_when_git_is_missing` | I | the switched-off repo with `PATH` empty so `git` can't start → `ask` for `rm -rf build` |
| R11d | `test_bad_switch_keeps_askfirst_on` | I | settings `["<repo>".askfirst]\nenabled = "no"` → `ask` for `rm -rf build` naming `could not read ~/.claude/dev-standards.toml (ValueError)` |
| R11a | `test_bad_settings_are_rejected` | U | `["/r".askfirst` (invalid TOML), `enabled = false`, `["/r"]\naskfirst = 1`, `["/r".askfirst]\nother = 1`, `["rel".askfirst]\nallowed_secrets = [".env"]`, and `["~/r".askfirst]` with `allowed_secrets` of `["/x/.env"]`, `["~/.env"]`, `[""]`, `".env"`, `[1]`; `["/r".askfirst]\nenabled = "no"` and `enabled = 1` → `ValueError` |
| R11a | `test_allowed_secret_passes_through_the_hook` | I | `HOME` is a temp dir whose settings allow `<home>/r/.env`; Bash `cat .env` with `cwd` `<home>/r` → empty stdout |
| R11a | `test_allowed_secret_still_asks_in_another_repo` | I | same settings, `cwd` `<home>/s` → asks `touches a likely secret file: .env` |
| R11a | `test_unreadable_settings_are_named` | I | settings `["/r".askfirst` → Bash `cat .env` asks with exactly `askfirst: touches a likely secret file: .env; could not read ~/.claude/dev-standards.toml (TOMLDecodeError)` |
| R11a | `test_unreadable_settings_alone_do_not_ask` | I | same settings, Bash `git status` → empty stdout |
| R11a | `test_settings_that_cannot_be_opened_are_named` *(added)* | I | the settings path is a directory → Bash `cat .env` asks naming `could not read ~/.claude/dev-standards.toml (IsADirectoryError)` |
| R11b | `test_allowed_secret_passes` | U | files `{"/r/.env", "/r/sub/.env.local", "/h/a/.env"}`, home `/h`, cwd `/r`: `cat .env`, `cat /r/.env`, `cat sub/../.env` *(added)*, `ENV_FILE=/r/.env python x.py` *(user)*, `ENV_FILE=~/a/.env python x.py` *(user)*, `uv run --env-file=.env app`, `bash -c "cat sub/.env.local"` *(added)*, `Read` `/r/.env`, `Read` `.env`, `Edit` `sub/.env.local`, `Grep` path `/r/sub/.env.local`; with cwd `/x`: `cd /r && grep K .env` *(user)*, `cd ~/a; cat .env`, `cd /r\ncat sub/.env.local` → `()` |
| R11b | `test_allowed_secret_still_asks_otherwise` | U | same allowance, cwd `/r`: `cat .env.local`, `cat sub/.env`, `cat .ENV`, `cat .env*`, `cat $D/.env`, `cd sub && cat .env`, `cd /r; cd sub; cat .env`, `cd "/r" && cat .env`, `cd $R && cat .env`, `cd /r || cat .env`, `cd /r & cat .env`, `true; cd /r; cat .env`, `pushd /r && cat .env`, `env -C /r cat .env`, `env --chdir=/r cat .env`, `git -C /r diff .env`, `make --directory=/r .env`, `find . -execdir cat .env \;`, `Grep` glob `.env` → `touches a likely secret file`; `rm .env` → exactly `("deletes files: rm .env",)`; with no cwd, `cat .env` and `Read` `.env` → `touches a likely secret file` |
| R11c | `test_settings_edits_ask` | U | `Write`, `Edit` and `MultiEdit` on `/h/.claude/dev-standards.toml`, Bash `echo x >> ~/.claude/dev-standards.toml`, `sed -i s/a/b/ /h/.claude/DEV-STANDARDS.toml`, `cat ~/.claude/dev-standards.toml` *(added: reads through Bash ask too)*, `X=dev-standards.toml`, `echo x > ~/.claude/dev-stan*.toml`, `cp x ~/.claude/dev-standards.{toml,txt}`, `cp x ~/.claude/*.toml`, `cp x ~/.claude/*` *(added)* → `touches the dev-standards settings` |
| R11c | `test_globs_that_expand_in_claude_ask` | U | home `/h`, cwd `/r`: `cd ~/.claude && echo x > *.toml`, `cd ~/.claude && sed -i '' s/a/b/ *.*`, `cd ~/.claude && cp evil.toml *`, `cd /tmp; cd ~/.claude; cp x *.toml`, `pushd ~/.claude && cp x *`, `cd ~/.claude/sub && cp x ../*.toml`; cwd `/h/.claude`: `cp x *.toml`; cwd `/h/.CLAUDE`: `cp x *` *(added)* → `touches the dev-standards settings` |
| R11c | `test_globs_elsewhere_pass`, `test_other_toml_files_pass`, `test_settings_reads_pass` | U | cwd `/r`: `ls *.toml`, `cd sub && ls *.toml`, `grep -n x *`, `cd /tmp && cat *`; no cwd: `ls *.toml`, `cat pyproject.toml`, `cp x .claude/a.json`; `Read` and `Grep` path on `/h/.claude/dev-standards.toml` → `()` |
| R11c | `test_settings_write_asks_through_the_hook` | I | `Write` on `<home>/.claude/dev-standards.toml` → asks `askfirst: touches the dev-standards settings: <home>/.claude/dev-standards.toml` |
| R12 | `test_reasons_are_ordered_and_distinct` | U | `rm a && git push && rm a && cat .env` → `("deletes files: rm a", "changes git state: git push", "touches a likely secret file: .env")` |
| R12 | `test_long_command_is_cut` | U | `rm` + 100 file names → the `<shown>` part is 80 characters plus `…` |
| R12 | `test_ask_reply_shape` | I | event `{"tool_name":"Bash","tool_input":{"command":"git push"}}` → stdout is exactly the Interface JSON with reason `askfirst: changes git state: git push`; exit 0 |
| R12 | `test_no_match_prints_nothing` | I | `{"tool_name":"Bash","tool_input":{"command":"git status"}}` and `{"tool_name":"Read","tool_input":{"file_path":"a.py"}}` → empty stdout, exit 0 |
| R13 | `test_unchecked_call_asks` | I | stdin `not json`, stdin `[]`, Bash `echo "unterminated` → `ask` with reason starting `askfirst: could not check this call (`; exit 0 |
| R13 | `test_tool_input_that_is_not_an_object_asks` *(added)* | I | Bash with `tool_input` a string, and a list → `ask` with `askfirst: could not check this call (TypeError)` |
| R13 | `test_broken_install_asks` | I | `run_askfirst.py` copied into a temp dir next to an `askfirst/__init__.py` that raises `ImportError` → `ask` reply naming `ImportError`; exit 0 |
| R14 | `test_subagent_is_asked_too` | I | the R12 push event plus `"agent_id": "a1"` → `ask` with `askfirst: changes git state: git push` |
| R15 | `test_plugin_agrees_with_gate_and_settings` (in `tests/test_repository.py`) | U | passes with the entry in both files |
| R15 | — | command | `uv run pytest --collect-only -q` at the repository root lists `hooks/askfirst/tests` |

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
| Single-quoted `'$(rm x)'`, `` '`' `` or `'f('` *(added)* | Literal text; bash runs nothing there, so it passes (R8). Scanning raw text instead broke the lexer on common read-only commands such as ``grep -o '`x`' f \| tr -d '`'``, and every one asked. |
| A quote bash does not see: `"it's $(rm x)"`, `` \'`rm x`\' ``, `# it's` before a later line, `$'\''` *(added)* | Hides nothing; the substitution is still checked (R8). |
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
| `cd ~/repo && grep KEY .env` with `.env` allowed *(user)* | Passes: a leading `cd` to a literal path counts (R11b). Any other `cd`, `pushd`, `-C` or `-execdir` makes a relative path ask, since the hook can't tell which `.env` it names. |
| `grep -C3 KEY .env` with `.env` allowed *(added)* | Asks: `-C…` is read as a directory change (R11b). Accepted; `grep -A3 -B3` or an absolute path passes. |
| `grep -r KEY --include=.env .` *(added)* | Asks unless `<cwd>/.env` is allowed (R11, R11b); allowed, it may also read `.env` files below, as `grep -r KEY .` already does (Non-goals). `Grep` with `glob` `.env` always asks (R11b). |
| A repo key typed as `askfrist` *(added)* | Not askfirst's sub-table, so it is ignored and the file asks as before (R11a). |
| A symlink to an allowed file, or the same `.env` in a worktree *(added)* | Asks. Only the exact path listed is allowed, and nothing is resolved on disk (R11b). |
| An allowed file that is also deleted or committed: `rm .env`, `git add .env` *(added)* | Asks with `deletes files` or `changes git state`; only the secret reason is dropped (R11b). |
| A repo listed twice, or the same file under two repos *(added)* | The allowed files are a set; duplicates change nothing (R11a). Two keys for one repo with different `enabled` values: `true` wins (R11d). |
| A command in a switched-off repo that reaches outside it *(added)* | Passes: the switch follows the session's `cwd` (R11d, Non-goals). |
| A repo nested inside a switched-off one *(added)* | Its own git root has no switch, so askfirst is on there (R11d). |
| A submodule of a switched-off repo *(added)* | Its git root is its own checkout and its common dir sits under the superproject's `.git/modules`, so the superproject's switch doesn't reach it; it needs its own table. |
| Settings with a typo inside `askfirst` *(added)* | Allows nothing and says so whenever the call asks (R11a). |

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
- `pyproject.toml` at the root and `hooks/pyproject.toml`: `askfirst/tests` in
  `testpaths`.
- `README.md`: "What's inside", which counts askfirst among the sets of hooks,
  with an askfirst bullet.
- `docs/install.md`: each sentence that names the hooks needing the `hooks`
  block merged, and the "use one route" warning, which also means two prompts
  per guarded call.
- `docs/specs/README.md`: this spec's row.
- `README.md` "Turning it off" and `docs/quality-gate.md`: the shared
  `~/.claude/dev-standards.toml`, its shape, and that askfirst's part lets
  named secret files through or turns askfirst off for one repo; the README's
  layers table, whose Hooks row says askfirst has no switch.
- `hooks/askfirst/tests/test_launcher.py`: `_run` sets `HOME` to a temp dir.

## Decisions

| Decision | By | Rests on |
| --- | --- | --- |
| A repo's `askfirst.enabled = false` drops every reason but the settings guard | user | Matches devgate's switch; the guard stays so a switched-off session can't turn askfirst off elsewhere or allow itself secrets. |
| The repo is found like devgate's: git root and main checkout, worktree table on top | user | Subdirectories and worktrees count; costs one `git rev-parse` per call. |
| Anything that stops finding the repo or reading the switch leaves askfirst on | default, stated | A failure must not switch the hook off. |
| `git add` (except intent-to-add) and `git commit` ask | user | Matches the user's existing `permissions.ask` list. |
| `git add -N` passes | user | 18 of 46 asks in a day were intent-to-add calls by docs sessions; it stages no content. |
| Force-push to `main` asks, like any push. Nothing is denied | user | "Always ask" chosen over blocking a few catastrophic commands. |
| Mimic the user's existing `ask` list for deletion and git | user | The `permissions.ask` rules the user already kept in a repo's local settings. |
| `gh`/`glab` writes ask | user | Chosen. Package publishing and infra commands were offered and not chosen. |
| Secret files ask, through file tools and Bash | user | Chosen. The patterns marked *(added)* go beyond the user's list and can be dropped. |
| No repo configuration | user | A repo file is something Claude could edit to get around the guard. |
| Allowed secret files live in the user's `~/.claude/dev-standards.toml`, shared with devgate, one table per repo | user | A cloned repo can't grant itself anything. devgate keeps its settings in the same file for the same reason. |
| An allowed file passes through every tool, not only Bash | user | Simple and predictable; Bash `cat` would read it anyway. |
| Allowed entries are exact paths, not globs | user | One entry can't cover more than intended. |
| `*.json` globs pass, using `file.json` as a second control | user | 5 of 43 asks between 4 and 7 December were `--include=*.json`, `data/*/*.json` and `*.json` searches. `credentials*.json` still asks. |
| `git tag` with only display options lists | user | `git tag --sort=-v:refname` asked twice. Checked on git 2.56: with no tag name these options list, and with one git creates the tag. |
| A leading `cd` to a literal path counts; any other directory change makes relative paths name nothing | user | All 16 `.env` asks from 4 to 7 December started with `cd`. Tracking `cd` through `\|\|`, `&`, subshells and loops is machinery the user declined. |
| Edits to `dev-standards.toml` ask, and so does any Bash word naming it | default, stated | Otherwise Claude could allow itself a secret or turn devgate off. Bash can't tell a read from a write, so reads there ask too. |
| `Grep`'s `glob` never names an allowed file; `--include=` values in Bash are not special-cased | default, stated | A glob matches at any depth. A Bash recursive search already passes under Non-goals. |
| askfirst checks only its own sub-tables and the repo keys that carry one | default, stated | A mistake in devgate's part shouldn't change what askfirst allows. |
| Bad settings allow nothing and are named in the reply | default, stated | Failing closed keeps secrets guarded; naming the error tells the user why an allowed file still asks. Calls that would not ask stay silent. |
| Hook, not permission rules | docs | Plugins can't ship rules, and rules miss wrapped commands (Data and domain). |
| No permission block in `settings.example.json` | default, stated | The copy route installs the hook too, and a second copy of the rules would drift. |
| Read forms of `git config`, `stash`, `tag`, `branch` pass | default, stated | A hook can tell reads from writes, which prefix rules can't. A prefix rule list asks for all of them only because of that limit. |
| `gh`/`glab` use a list of reads; everything else asks | default, stated | New write commands are caught without changing the hook. |
| Failures ask (R13), unlike the context hooks, which fail open | default, stated | A broken guard should be loud, not silently off. The cost is a prompt on each call until it is fixed. A timeout or a missing `python3` still fails open, because Claude Code treats those as non-blocking errors. |
| Globs that could name a secret ask, using probe names with `file.txt` and `file.json` as controls | default, stated | Without this, `cp .env* x` would get around R11. The controls keep `*`, `*.*` and `*.json` from asking on every glob. |
| Read forms of `tag`, `config` and `stash` are listed exactly, and everything else asks | default, stated | Asking on something unknown is cheap. Missing a write is the failure this hook exists to stop. |
| Named `askfirst`, not `guard` | default, stated | `hooks/context/guard.py` already exists, and the name says what the hook does. |
| Spec frontmatter and `docs/specs/README.md` index | default, stated | Follows `docs-maintenance`. |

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
