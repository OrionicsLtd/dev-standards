"""Report rendering: the summary printed to the terminal against the full report on disk."""

from advisories.osv import Advisory, Vulnerable
from advisories.report import dependencies, exploited, exploited_summary, runtimes
from advisories.runtimes import Assessment, Runtime


def _package(name: str, *ids: str) -> Vulnerable:
    advisory = Advisory(ids, f"{name} is broken", 7.5, "2.0")
    return Vulnerable("PyPI", name, "1.0", "uv.lock", (advisory,))


PACKAGES = [_package(f"pkg{n}", f"GHSA-{n}") for n in range(7)]
KEV_ENTRY = {
    "dateAdded": "2026-11-10",
    "vendorProject": "Microsoft",
    "product": "Office",
    "cveID": "CVE-2026-1",
    "vulnerabilityName": "Office flaw",
    "dueDate": "2026-11-24",
}


def _rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(("| PyPI", "| npm"))]


def test_dependencies_counts_what_needs_attention() -> None:
    found = [
        _package("evil", "MAL-1"),
        _package("hit", "CVE-2026-9"),
        _package("plain", "GHSA-1"),
    ]
    text = dependencies(found, {"CVE-2026-9": {}}, {})
    assert "3 vulnerable packages: 1 malicious, 1 exploited in the wild." in text


def test_summary_keeps_the_five_most_urgent_rows() -> None:
    found = [*PACKAGES, _package("evil", "MAL-1")]
    text = dependencies(found, {}, {}, summary=True)
    rows = _rows(text)
    assert len(rows) == 5
    assert "`evil`" in rows[0]
    assert "3 more in the full report." in text


BIG = [
    Vulnerable(
        "npm",
        "big",
        "1.0",
        "package-lock.json",
        tuple(Advisory((f"GHSA-{n}",), f"bug {n}", float(n), "2.0") for n in range(6)),
    )
]


def test_summary_shows_the_three_most_urgent_advisories_of_a_package() -> None:
    (row,) = _rows(dependencies(BIG, {}, {}, summary=True))
    assert "GHSA-5" in row and "GHSA-4" in row and "GHSA-3" in row
    assert "GHSA-2" not in row and "+3 more" in row


def test_full_report_shows_every_advisory_of_a_package() -> None:
    (row,) = _rows(dependencies(BIG, {}, {}))
    assert all(f"GHSA-{n} " in row for n in range(6)) and "more" not in row


def test_dependencies_without_limit_lists_every_package() -> None:
    text = dependencies(PACKAGES, {}, {})
    assert len(_rows(text)) == len(PACKAGES)
    assert "more in the full report" not in text


def test_summary_below_the_limit_adds_no_more_line() -> None:
    text = dependencies(PACKAGES[:2], {}, {}, summary=True)
    assert len(_rows(text)) == 2 and "more in the full report" not in text


def test_exploited_summary_groups_products_by_vendor() -> None:
    entries = [
        KEV_ENTRY,
        {**KEV_ENTRY, "product": "Windows", "cveID": "CVE-2026-2"},
        {**KEV_ENTRY, "product": "Office", "cveID": "CVE-2026-3"},
        {**KEV_ENTRY, "vendorProject": "Apple", "product": "iOS", "cveID": "CVE-2026-4"},
    ]
    text = exploited_summary(entries, 30)
    assert text == (
        "## Actively exploited (last 30 days)\n\n"
        "4 added. By vendor: Apple (iOS); Microsoft (Office, Windows)\n"
    )


def test_exploited_lists_entries_newest_first() -> None:
    older = {**KEV_ENTRY, "dateAdded": "2026-11-01", "cveID": "CVE-2026-2", "dueDate": "2026-11-15"}
    assert exploited([older, KEV_ENTRY], 30) == (
        "## Actively exploited (last 30 days)\n\n"
        "| Added | Vendor / product | CVE | Vulnerability | Due |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| 2026-11-10 | Microsoft / Office | CVE-2026-1 | Office flaw | 2026-11-24 |\n"
        "| 2026-11-01 | Microsoft / Office | CVE-2026-2 | Office flaw | 2026-11-15 |\n"
    )


def test_exploited_summary_with_nothing_added_says_so() -> None:
    assert exploited_summary([], 7) == "## Actively exploited (last 7 days)\n\nNone added.\n"


def test_runtimes_lists_urgent_ones_first_in_bold() -> None:
    stale = Assessment(
        Runtime("python", "3.12.3", "Dockerfile"), "3.12.15", "behind the latest patch", False
    )
    missing = Assessment(
        Runtime("node", "24.18.0", "this machine"), "24.22.1", "security release missing", True
    )
    assert runtimes([stale, missing]) == (
        "## Runtimes\n\n"
        "| Runtime | Version | Latest in line | Status | Where |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| node | 24.18.0 | 24.22.1 | **security release missing** | this machine |\n"
        "| python | 3.12.3 | 3.12.15 | behind the latest patch | Dockerfile |\n"
    )


def test_runtimes_without_any_says_so() -> None:
    assert runtimes([]) == "## Runtimes\n\nNo runtimes found.\n"
