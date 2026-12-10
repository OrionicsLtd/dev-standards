"""Version ordering and osv-scanner report parsing, against a trimmed real report."""

import json
from pathlib import Path

import pytest

from advisories.osv import fixed_version, parse
from advisories.versions import key, newer

FIXTURE = Path(__file__).parent / "fixtures" / "osv.json"


TWO_INTERVALS = {
    "affected": [
        {
            "package": {"name": "lib"},
            "ranges": [
                {"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.2.5"}]},
                {"type": "ECOSYSTEM", "events": [{"introduced": "2.0"}, {"fixed": "2.0.3"}]},
            ],
        }
    ]
}


@pytest.mark.parametrize(
    ("candidate", "current"),
    [
        ("4.14.10", "4.14.2"),
        ("2026.10.19", "2026.6.17"),
        ("1.0.0", "1.0.0rc1"),
        ("1.0.0.post1", "1.0.0"),
    ],
)
def test_newer_orders_numerically_with_pre_and_post_releases(candidate: str, current: str) -> None:
    assert newer(candidate, current) and not newer(current, candidate)


@pytest.mark.parametrize(("a", "b"), [("1.0.0", "1.0"), ("v24.22.1", "24.22.1")])
def test_key_ignores_trailing_zeros_and_a_v_prefix(a: str, b: str) -> None:
    assert key(a) == key(b)


@pytest.mark.parametrize(("version", "fix"), [("1.2.0", "1.2.5"), ("2.0.1", "2.0.3")])
def test_fixed_version_picks_the_interval_containing_the_installed_version(
    version: str, fix: str
) -> None:
    assert fixed_version(TWO_INTERVALS, "lib", version) == fix


def test_fixed_version_ignores_other_packages() -> None:
    assert fixed_version(TWO_INTERVALS, "Other", "1.0") is None


def test_unfixed_interval_has_no_target() -> None:
    record = {
        "affected": [
            {
                "package": {"name": "lib"},
                "ranges": [{"type": "SEMVER", "events": [{"introduced": "1.0"}]}],
            }
        ]
    }
    assert fixed_version(record, "lib", "1.5") is None


FOUND = {p.name: p for p in parse(json.loads(FIXTURE.read_text()), Path("/repo"))}


def test_parse_folds_duplicate_records_into_one_advisory() -> None:
    assert [a.ids for a in FOUND["certifi"].advisories] == [
        ("GHSA-6q48-6c7w-9gw2", "PYSEC-2026-4320")
    ]
    assert len(FOUND["anyio"].advisories) == 3


def test_parse_reads_the_lockfile_relative_to_the_root() -> None:
    assert FOUND["anyio"].source == "uv.lock"


@pytest.mark.parametrize(("name", "target"), [("anyio", "4.14.2"), ("certifi", "2026.10.19")])
def test_parse_targets_the_version_fixing_every_advisory(name: str, target: str) -> None:
    assert FOUND[name].target == target


def test_parse_takes_severity_from_the_group() -> None:
    assert FOUND["certifi"].advisories[0].severity == 9.1


def test_malicious_records_are_flagged() -> None:
    report = {
        "results": [
            {
                "source": {"path": "package-lock.json"},
                "packages": [
                    {
                        "package": {"name": "evil", "version": "1.0.1", "ecosystem": "npm"},
                        "vulnerabilities": [{"id": "MAL-2026-1", "summary": "Malicious code"}],
                        "groups": [{"ids": ["MAL-2026-1"]}],
                    }
                ],
            }
        ]
    }
    (package,) = parse(report)
    assert package.advisories[0].malicious
    assert package.target is None
