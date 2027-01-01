"""FR-16.25, FR-16.26 (#200): light drawing and a measurement of what the browser clients cost."""
import json
import subprocess
from dataclasses import replace

import pytest

from addon_forge import browser_client as bc, cli, resources
from addon_forge.browser_client import BrowserClient
from addon_forge.browser_session import run_browser_session
from test_browser_backend import CREDS, FakeClient, _factory, _plan


@pytest.mark.parametrize("light", [False, True])
def test_light_drawing_is_asked_for_in_the_pages_address_only_when_wanted(tmp_path, monkeypatch, light):
    spawned = []

    class Proc:
        pid, returncode = 4242, None

        def poll(self):
            return None
    monkeypatch.setattr(BrowserClient, "_wait_http", lambda self, url, timeout: None)
    monkeypatch.setattr(bc, "find_chromium", lambda configured=None: tmp_path / "chrome")
    client = BrowserClient(client_dir=tmp_path, client_files=tmp_path, run_dir=tmp_path / "run", realm=(1, 2),
                           logins={"1": ("A", "x"), "2": ("B", "y")}, light=light,
                           popen=lambda argv, **kw: spawned.append(argv) or Proc())
    client.start()
    pages = [argv[-1] for argv in spawned if "--headless=new" in argv]
    assert len(pages) == 2 and all(("&draw=light" in page) is light for page in pages)


def test_a_session_uses_both_only_when_asked_and_names_them_in_the_result(tmp_path, monkeypatch):
    monkeypatch.setattr(resources, "usage", lambda pids: {"processes": len(pids), "cpu_seconds": 12.0, "peak_ram_mb": 900})
    cfg, plan = _plan(tmp_path)

    def run(config):
        FakeClient.instances.clear()
        return run_browser_session(config, plan, approve=True, client_factory=_factory(), credentials=CREDS.get,
                                   checkout=lambda _: "c0ffee")
    plain = run(cfg)
    assert "drawing" not in plain and "resources" not in plain and "light" not in FakeClient.instances[0].kwargs
    result = run(replace(cfg, browser_light=True, browser_measure=True))
    assert result["status"] == "passed" and result["drawing"] == "light"
    assert FakeClient.instances[0].kwargs["light"] is True
    assert result["resources"]["cpu_seconds"] == 12.0
    saved = json.loads((tmp_path / ".forge-runs" / f"{result['run_id']}.json").read_text(encoding="utf-8"))
    assert saved["resources"] == result["resources"]


def test_a_failed_measurement_never_changes_the_outcome(tmp_path, monkeypatch):
    monkeypatch.setattr(resources, "usage", lambda pids: (_ for _ in ()).throw(OSError("no powershell")))
    cfg, plan = _plan(tmp_path)
    result = run_browser_session(replace(cfg, browser_measure=True), plan, approve=True, client_factory=_factory(),
                                 credentials=CREDS.get, checkout=lambda _: "c0ffee")
    assert result["status"] == "passed" and result["resources"] == {"error": "no powershell"}


def _rows(*rows):
    keys = ("ProcessId", "ParentProcessId", "KernelModeTime", "UserModeTime", "PeakWorkingSetSize")
    return json.dumps([dict(zip(keys, row)) for row in rows])


def test_usage_counts_our_processes_and_their_children_only(monkeypatch):
    monkeypatch.setattr(resources.sys, "platform", "win32")
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=_rows(
            (10, 1, 10_000_000, 20_000_000, 100 * 1024), (11, 10, 0, 30_000_000, 200 * 1024),
            (12, 11, 5_000_000, 0, 50 * 1024), (99, 1, 900_000_000, 0, 9000 * 1024), (1, 1, 0, 0, 1)), stderr="")
    assert resources.usage([10], run=run) == {"processes": 3, "cpu_seconds": 6.5, "peak_ram_mb": 350}
    assert all("10" != part for part in seen[0]), "no value goes into the command"


def test_usage_says_when_it_cannot_measure(monkeypatch):
    monkeypatch.setattr(resources.sys, "platform", "linux")
    with pytest.raises(OSError, match="Windows only"):
        resources.usage([1], run=lambda *a, **k: pytest.fail("nothing to run"))


@pytest.mark.parametrize("lanes", [[], ["--lanes", "2"]])
def test_the_command_passes_both_options_on(tmp_path, monkeypatch, lanes):
    from addon_forge import browser_session
    cfg, plan = _plan(tmp_path)
    seen = []
    monkeypatch.setattr(cli, "load_config", lambda path: cfg)
    for name in ("run_browser_batch", "run_browser_lanes"):
        monkeypatch.setattr(browser_session, name,
                            lambda config, plans, **kw: seen.append(config) or [{"status": "plan_only"}])
    assert cli.main(["agent", "session", str(plan), *lanes]) == 0
    assert cli.main(["agent", "session", str(plan), *lanes, "--light", "--measure"]) == 0
    assert [(c.browser_light, c.browser_measure) for c in seen] == [(False, False), (True, True)]
