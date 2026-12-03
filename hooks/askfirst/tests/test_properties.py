"""Cross-product checks: no wrapping hides a guarded command, and none invents a match."""

import pytest

from askfirst.rules import reasons

from .test_rules import FORGE_READS, FORGE_WRITES, GIT_ALWAYS, GIT_CONDITIONAL, GIT_READS

TEMPLATES = (
    "{}",
    "cd x && {}",
    "true; {}",
    "bash -c '{}'",
    "echo $({})",
    "env A=1 {}",
    "( {} )",
    ">&2 {}",
    "{} 2>&1",
    "sudo -u u {}",
    "if true; then {}; fi",
)
GUARDED = (
    *(
        (command, "deletes files")
        for command in ("rm a", "rm -rf build", "rmdir d", "unlink f", "shred -u f", "trash x")
    ),
    *((f"git {args}", "changes git state") for args in GIT_ALWAYS),
    *((command, "changes git state") for command in GIT_CONDITIONAL),
    *((command, "writes to GitHub or GitLab") for command in FORGE_WRITES),
)
READS = (*GIT_READS, *FORGE_READS)


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize(("command", "label"), GUARDED)
def test_wrapping_never_hides_a_match(template: str, command: str, label: str) -> None:
    found = reasons("Bash", {"command": template.format(command)})
    assert any(reason.startswith(f"{label}: ") for reason in found)


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("command", READS)
def test_wrapping_never_invents_a_match(template: str, command: str) -> None:
    assert reasons("Bash", {"command": template.format(command)}) == ()
