"""FR-10.27 (#173): master_loot brings the plan's third player into the group."""
import json
from types import SimpleNamespace

import pytest

from addon_forge import go_runner, loot_scenario
from addon_forge.browser_session import unsupported


class Realm:
    """The Go fixture and three clients: each accepted invite lets the fixture publish its next status."""

    def __init__(self, monkeypatch, stop_after=None):
        self.accepted, self.left, self.env, self.exited, self.stop_after = [], [], None, None, stop_after
        self.ready = None
        monkeypatch.setattr(loot_scenario, "_preflight", lambda realm, **kwargs: ("pw", 3306))
        monkeypatch.setattr(loot_scenario.time, "sleep", lambda s: None)
        monkeypatch.setattr(go_runner, "remove", lambda name, **_: None)
        monkeypatch.setattr(loot_scenario.subprocess, "Popen", self.popen)

    def popen(self, argv, *, cwd, env, stdout, stderr):
        from pathlib import Path
        self.env, self.ready = env, Path(env["FORGE_LOOT_READY"])
        self.publish("invite_sent")
        return self

    def publish(self, status):
        self.ready.write_text(json.dumps({"status": status, "bot": "Flobot", "item": 20513,
                                          "names": ["Forge-Beuteboss"]}), encoding="utf-8")

    def poll(self):
        return self.exited

    def wait(self, timeout=None):
        return 0

    def rpc(self, method, params, expected_pid=None):
        code = params["code"]
        if code == loot_scenario.LEAVE_PARTY_CODE:
            self.left.append(expected_pid)
        if code == "return GetNumPartyMembers()":
            return {"ok": True, "result": 0.0}
        if code == loot_scenario.FIND_INVITE_CODE:
            return {"ok": True, "result": "StaticPopup1"}
        if "Button1" in code:
            self.accepted.append(expected_pid)
            if len(self.accepted) == self.stop_after:
                self.exited = 1          # the Go side: "member character ... did not join party"
            else:
                self.publish(["member_invite_sent", "member2_invite_sent", "master_loot_ready"][len(self.accepted) - 1])
            return {"ok": True, "result": True}
        if code.startswith("TargetUnit("):
            return {"ok": True, "result": 1}
        return {"ok": True, "result": 1}

    def fixture(self, tmp_path, **options):
        client = loot_scenario.FixtureClient(rpc=self.rpc, pid=1, member_pid=2, member2_pid=3,
                                             screenshot=lambda path, role="main": path)
        return loot_scenario.master_loot_fixture(
            SimpleNamespace(realm_dir=tmp_path, fixtures="host"), character="Forgechar", output=tmp_path / "out",
            client=client, **{"member": "Raidmember", "member2": "Raidhelper", **options})


def test_all_three_join_in_order_and_leave_again(tmp_path, monkeypatch):
    realm = Realm(monkeypatch)
    with realm.fixture(tmp_path) as fixture:
        assert fixture["item"] == 20513 and fixture["corpse_name"] == "Forge-Beuteboss"
        assert realm.accepted == [1, 2, 3]
        assert realm.env["FORGE_MEMBER_CHARACTER"] == "Raidmember"
        assert realm.env["FORGE_MEMBER2_CHARACTER"] == "Raidhelper"
        before = sorted(realm.left)
    assert before == [1, 2, 3], "stale parties are left before the start"
    assert sorted(realm.left[3:]) == [1, 2, 3]


def test_a_third_player_that_never_joins_ends_the_fixture(tmp_path, monkeypatch):
    realm = Realm(monkeypatch, stop_after=3)
    with pytest.raises(RuntimeError, match="exited before reporting 'master_loot_ready'"):
        with realm.fixture(tmp_path):
            pytest.fail("the plan must not run")
    assert sorted(realm.left[3:]) == [1, 2, 3]


@pytest.mark.parametrize("names", [{"member": None}, {"member2": "Raidmember"}, {"member2": "Forgechar"},
                                   {"member2": "bad name"}])
def test_a_wrong_third_name_never_starts_the_fixture(tmp_path, monkeypatch, names):
    realm = Realm(monkeypatch)
    with pytest.raises(ValueError, match="member2"):
        with realm.fixture(tmp_path, **names):
            pytest.fail("the fixture must not start")
    assert realm.env is None and realm.left == []


def test_the_browser_backend_takes_such_plans():
    assert unsupported({"fixtures": ["master_loot"], "member": "Raidmember", "member2": "Raidhelper"}) == []
