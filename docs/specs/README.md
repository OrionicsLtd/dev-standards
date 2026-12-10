# Specs

| Spec | Status | Description |
| --- | --- | --- |
| [askfirst](askfirst.md) | built | A PreToolUse hook that makes Claude ask before deleting files, changing git state, writing to GitHub or GitLab, or touching likely secret files. |
| [devgate checks](devgate-checks.md) | built | Which checks devgate runs at the end of a turn, found from the repository's own tooling in Python, JS/TS, Go, Rust, Solidity and shell, and which changed files each one sees. |
| [devgate module limit](devgate-modules.md) | built | devgate's limit on code modules per package — which new modules count as the session's, and when a crowded package blocks the end of a turn. |
| [routing evals and repository lint](../../evals/README.md) | built | The routing eval over the skill descriptions and the lint of the skill, agent, hook and plugin files, run offline as part of the repository's test suite. |
