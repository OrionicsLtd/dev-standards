"""The command line through `main` and its launcher: a short summary on stdout, the full report
in a file.

The network, the clock and the tools the suite can't assume (osv-scanner, runtimes) are faked;
the feed cache points at a temp dir so a real cache on this machine is never read.
"""

import copy
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from advisories import feeds
from advisories.cli import main

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE = FIXTURES / "osv.json"
LAUNCHER = Path(__file__).parents[2] / "run_advisories.py"
TODAY = datetime.date(2026, 11, 20)
FIXTURE_CVES = "CVE-2026-63349,CVE-2026-63374,CVE-2026-64847"
UNREACHABLE_PROXY = "http://127.0.0.1:9"


def _kev_entry(days_ago: int, cve: str, vendor: str) -> dict[str, str]:
    added = (TODAY - datetime.timedelta(days=days_ago)).isoformat()
    return {
        "dateAdded": added,
        "vendorProject": vendor,
        "product": "Server",
        "cveID": cve,
        "vulnerabilityName": f"{vendor} Server flaw",
        "dueDate": added,
    }


KEV = {
    "vulnerabilities": [
        _kev_entry(1, "CVE-2026-11", "Acme"),
        _kev_entry(2, "CVE-2026-12", "Globex"),
        _kev_entry(60, "CVE-2026-13", "Initech"),
    ]
}


@pytest.fixture(autouse=True)
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Serve only the URLs a test registers; every other request fails as if offline."""
    responses: dict[str, Any] = {}

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        if request.full_url not in responses:
            raise urllib.error.URLError("offline")
        return io.BytesIO(json.dumps(responses[request.full_url]).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(feeds, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return responses


def _report_path(stdout: str) -> Path:
    (line,) = [line for line in stdout.splitlines() if line.startswith("Full report: ")]
    return Path(line.removeprefix("Full report: "))


def test_hot_prints_a_summary_and_writes_the_table(
    offline: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    offline[feeds.KEV_URL] = KEV
    output = tmp_path / "hot.md"
    assert main(["hot", "--days", "30", "--output", str(output)], TODAY) == 0
    stdout = capsys.readouterr().out
    assert "2 added. By vendor: Acme (Server); Globex (Server)" in stdout
    assert "CVE-2026-11" not in stdout
    assert _report_path(stdout) == output
    details = output.read_text()
    assert "CVE-2026-11" in details and "CVE-2026-12" in details
    assert "CVE-2026-13" not in details


def test_report_goes_to_a_new_temp_file_by_default(
    offline: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    offline[feeds.KEV_URL] = KEV
    assert main(["hot"], TODAY) == 0
    path = _report_path(capsys.readouterr().out)
    assert path.parent == tmp_path and path.name.startswith("advisories-hot-")
    assert "CVE-2026-12" in path.read_text()


def _osv_scanner(report: Path) -> str:
    """A recorded osv-scanner run: the report on stdout, exit 1 for vulnerabilities found."""
    return f"cat '{report}'\nexit 1"


def test_scan_prints_counts_and_writes_every_row(
    tmp_path: Path, fake_tool: Callable[[str, str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    fake_tool("osv-scanner", _osv_scanner(FIXTURE))
    output = tmp_path / "scan.md"
    assert main(["scan", str(tmp_path), "--output", str(output)], TODAY) == 0
    stdout = capsys.readouterr().out
    assert "2 vulnerable packages: 0 malicious, 0 exploited in the wild." in stdout
    assert "Feed unavailable" in stdout
    details = output.read_text()
    assert "`anyio`" in details and "`certifi`" in details
    assert _report_path(stdout) == output


def test_scan_summary_lists_five_packages_and_the_file_lists_all(
    tmp_path: Path, fake_tool: Callable[[str, str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    recorded = json.loads(FIXTURE.read_text())
    result = recorded["results"][0]
    packages = []
    for n in range(7):
        package = copy.deepcopy(result["packages"][0])
        package["package"]["name"] = f"pkg{n}"
        packages.append(package)
    report = tmp_path / "osv.json"
    report.write_text(json.dumps({"results": [{**result, "packages": packages}]}))
    fake_tool("osv-scanner", _osv_scanner(report))
    output = tmp_path / "scan.md"
    assert main(["scan", str(tmp_path), "--output", str(output)], TODAY) == 0
    stdout = capsys.readouterr().out
    assert stdout.count("| PyPI `pkg") == 5
    assert "2 more in the full report." in stdout
    assert output.read_text().count("| PyPI `pkg") == 7


def test_unwritable_output_is_an_error(
    offline: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    offline[feeds.KEV_URL] = KEV
    assert main(["hot", "--output", str(tmp_path / "missing" / "hot.md")], TODAY) == 1
    assert "error:" in capsys.readouterr().err


def test_scan_marks_exploited_and_likely_exploited_advisories(
    offline: dict[str, Any],
    tmp_path: Path,
    fake_tool: Callable[[str, str], None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_tool("osv-scanner", _osv_scanner(FIXTURE))
    offline[feeds.KEV_URL] = {"vulnerabilities": [_kev_entry(5, "CVE-2026-63374", "AnyIO")]}
    epss = json.loads((FIXTURES / "epss.json").read_text())
    # The recorded scores are all below the 1% the report shows; raise one above it.
    (tls,) = [row for row in epss["data"] if row["cve"] == "CVE-2026-63374"]
    tls["epss"] = "0.412000000"
    offline[feeds.EPSS_URL + FIXTURE_CVES] = epss
    output = tmp_path / "scan.md"
    assert main(["scan", str(tmp_path), "--output", str(output)], TODAY) == 0
    stdout = capsys.readouterr().out
    assert "2 vulnerable packages: 0 malicious, 1 exploited in the wild." in stdout
    assert "CVE-2026-63374 9.3 (exploited, EPSS 41%): AnyIO: TLSStream" in stdout
    assert "CVE-2026-64847 6.8: AnyIO process-pool" in output.read_text()


def test_failing_scanner_is_an_error(
    tmp_path: Path, fake_tool: Callable[[str, str], None], capsys: pytest.CaptureFixture[str]
) -> None:
    fake_tool("osv-scanner", "echo 'database unreachable' >&2\nexit 2")
    assert main(["scan", str(tmp_path)], TODAY) == 1
    assert capsys.readouterr().err == "error: osv-scanner failed (2): database unreachable\n"


def _launch(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Run the launcher as the skill does, with every feed request refused by a dead proxy."""
    offline_env = {"https_proxy": UNREACHABLE_PROXY, "no_proxy": ""}
    command = [sys.executable, "-I", str(LAUNCHER), *args]
    return subprocess.run(
        command, capture_output=True, text=True, env={**os.environ, **offline_env, **env}
    )


def test_launcher_scans_and_writes_the_report(
    tmp_path: Path, fake_tool: Callable[[str, str], None]
) -> None:
    fake_tool("osv-scanner", _osv_scanner(FIXTURE))
    repo, output = tmp_path / "repo", tmp_path / "scan.md"
    repo.mkdir()
    done = _launch("scan", str(repo), "--output", str(output), HOME=str(tmp_path))
    assert done.returncode == 0, done.stderr
    assert "Feed unavailable, results incomplete" in done.stdout
    assert "2 vulnerable packages: 0 malicious, 0 exploited in the wild." in done.stdout
    assert "## Runtimes\n\nNo runtimes found.\n" in done.stdout
    assert done.stdout.endswith(f"Full report: {output}\n")
    assert "`anyio`" in output.read_text()


def test_launcher_without_scanner_exits_with_install_hint(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    done = _launch("scan", str(tmp_path), PATH=str(empty), HOME=str(tmp_path))
    assert done.returncode == 1
    assert done.stderr == "osv-scanner is not installed: `brew install osv-scanner`\n"
