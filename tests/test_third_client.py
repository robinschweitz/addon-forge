"""FR-16.24 (#172): a plan's third player, `member2`, on a third browser page."""
import json

import pytest

from addon_forge import cli, vault
from addon_forge.browser_session import _groups, run_browser_lanes, run_browser_session
from addon_forge.scenario_plan import validate_plan, watch_paths
from test_browser_backend import CREDS, FakeClient, _factory, _plan, _report
from test_browser_batch import ReloadingClient, _helper, _run, _second

IN_WORLD = {"type": "player_in_world", "value": True}
THREE = {**CREDS, "member2": ("FORGEMEMBER2", "secret-member2")}
BASE = {"version": 1, "addon": "X1", "character": "Test", "peers": 0, "checks": [IN_WORLD]}


def test_a_third_player_is_validated_like_the_second():
    plan = validate_plan({**BASE, "companions": ["X2"], "member": "Raidmember", "member2": "Raidhelper",
                          "member2_addons": ["X2"],
                          "steps": [{"type": "click", "value": "XRoll", "client": "member2"}],
                          "checks": [IN_WORLD,
                                     {"type": "chat_contains", "value": "{member2} and {member}", "client": "member2"},
                                     {"type": "global_equals", "path": "XDB.a", "value": 1, "client": "member2"}]})
    assert plan["member2"] == "Raidhelper" and plan["member2_addons"] == ["X2"]
    assert plan["steps"][0]["client"] == "member2"
    assert plan["checks"][1]["value"] == "Raidhelper and Raidmember"
    assert watch_paths(plan, "member2") == ("XDB.a",) and watch_paths(plan, "member") == ()


@pytest.mark.parametrize("bad, message", [
    ({"member2": "Raidhelper"}, "needs a member"),
    ({"member": "Raidmember", "checks": [{**IN_WORLD, "client": "member2"}]}, "member2"),
    ({"member": "Raidmember", "steps": [{"type": "click", "value": "XRoll", "client": "member2"}]}, "member2"),
    ({"member": "Raidmember", "member2": "Raidmember"}, "different"),
    ({"member": "Raidmember", "member2": "Test"}, "different"),
    ({"member": "Raidmember", "member2": "main slot"}, "different"),
    ({"member": "Raidmember", "member2_addons": ["X1"]}, "member2_addons"),
    ({"member": "Raidmember", "member2": "Raidhelper", "member2_addons": ["Elsewhere"]}, "member2_addons"),
    ({"member": "Raidmember", "checks": [{"type": "chat_contains", "value": "{member2}"}]}, "member2"),
    ({"member": "Raidmember", "member2": "Raidhelper", "fixtures": ["master_loot"],
      "steps": [{"type": "peer_roll", "value": [1, 100], "client": "member2"}]}, "main client only"),
])
def test_wrong_third_players_are_refused(bad, message):
    with pytest.raises(ValueError, match=message):
        validate_plan({**BASE, **bad})


def test_three_pages_enter_the_world_and_each_is_judged_by_its_own_report(tmp_path):
    class Three(FakeClient):
        def rpc(self, page="1"):
            plain = super().rpc(page)

            def call(method, params, expected_pid=None):
                code = params["code"]
                if "RunJSON" not in code:
                    return plain(method, params, expected_pid)
                run_id = json.loads("[" + code.split("RunJSON(")[1].split(")")[0] + "]")[1]
                report = _report(run_id, None)
                report["snapshot"]["chat"] = [f"page {page}"]
                return {"ok": True, "result": json.dumps(report)}
            return call
    checks = [{"type": "chat_contains", "value": f"page {n}", **({"client": c} if c else {})}
              for n, c in ((1, None), (2, "member"), (3, "member2"))]
    cfg, plan = _plan(tmp_path, companions=["Helper"], member="Raidmember", member2="Raidhelper",
                      member2_addons=["ForgeExample"], checks=checks)
    _helper(tmp_path)
    FakeClient.instances.clear()
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **kw: Three(**kw),
                                 credentials=THREE.get, checkout=lambda _: "c0ffee")
    client = FakeClient.instances[0]
    assert result["status"] == "passed", result
    assert client.entered == [("1", "Forgechar"), ("2", "Raidmember"), ("3", "Raidhelper")]
    assert client.kwargs["logins"] == {"1": THREE["main"], "2": THREE["member"], "3": THREE["member2"]}
    assert set(result["test"]) == {"main", "member", "member2"}
    assert len(result["screenshots"]) == 3
    assert "Helper: disabled" in (client.wtf_dir / "Account" / "FORGEMEMBER2" / "AddOns.txt").read_text()
    assert not (client.wtf_dir / "Account" / "FORGEMEMBER" / "AddOns.txt").exists()


def test_a_missing_account_ends_the_session_before_any_client(tmp_path):
    cfg, plan = _plan(tmp_path, member="Raidmember", member2="Raidhelper")

    def credentials(slot):
        if slot == "member2":
            raise RuntimeError("No stored local test account.")
        return CREDS[slot]
    result = run_browser_session(cfg, plan, approve=True, client_factory=lambda **_: pytest.fail("started"),
                                 credentials=credentials, checkout=lambda _: "c0ffee")
    assert result["status"] == "infrastructure_error" and result["stage"] == "credentials"
    assert "member2" in result["error"]
    logged = json.loads((tmp_path / ".forge-runs" / "run-log.jsonl").read_text().splitlines()[-1])
    assert logged["status"] == "infrastructure_error"


def test_a_reload_selects_each_members_own_addons(tmp_path):
    cfg, first = _plan(tmp_path, companions=["Helper"], member="Raidmember", member2="Raidhelper")
    _helper(tmp_path)
    second = _second(tmp_path, "ForgeExample-two-acceptance.json", companions=["Helper"], member="Raidmember",
                     member2="Raidhelper", member2_addons=["Helper"])
    FakeClient.instances.clear()
    from addon_forge.browser_session import run_browser_batch

    class PerPage(ReloadingClient):
        """Each character has its own selection, as each account has its own AddOns.txt."""
        def select_addons(self, enabled, disabled, *, page="1"):
            self.selections.append((page, tuple(enabled), tuple(disabled)))
            self.enabled[page] = set(enabled)

        def loaded_addons(self, names, *, page="1"):
            return {name: name in self.enabled[page] for name in names}
    results = run_browser_batch(cfg, [first, second], approve=True, credentials=THREE.get,
                                checkout=lambda _: "c0ffee", client_factory=lambda **kw: PerPage(**kw))
    assert [r["status"] for r in results] == ["passed", "passed"], results
    client = FakeClient.instances[0]
    assert client.reloads == [("1", "Forgechar"), ("2", "Raidmember"), ("3", "Raidhelper")]
    assert client.selections == [("2", ("ForgeExample", "Helper", "ForgeTestBridge"), ()),
                                 ("3", ("Helper", "ForgeTestBridge"), ("ForgeExample",))]
    assert results[1]["member_loaded"] == ["ForgeExample", "Helper"]
    assert results[1]["member2_loaded"] == ["Helper"]


def test_plans_with_and_without_a_third_player_never_share_a_login():
    plan = {"character": "Test", "member": "Raidmember"}
    ready = [(0, {"plan": plan, "addons": ["a"]}), (1, {"plan": {**plan, "member2": "Raidhelper"}, "addons": ["a"]})]
    assert len(_groups(ready)) == 2


def test_three_player_plans_stay_in_lane_one(tmp_path):
    from dataclasses import replace
    cfg, plan = _plan(tmp_path, member="Raidmember", member2="Raidhelper")
    other = _second(tmp_path, "ForgeExample-b-acceptance.json")
    cfg = replace(cfg, browser_lanes=(("lane2", "Laneaa"),), browser_lane_members=(("lane2m", "Lanemaa"),))
    results = run_browser_lanes(cfg, [other, plan], lanes=2)
    assert results[1]["lane"] == {"index": 1, "character": "Forgechar", "member": "Raidmember", "member2": "Raidhelper"}


def test_the_third_player_has_its_own_vault_slot_and_command(tmp_path, monkeypatch, capsys):
    assert vault._vault_service(tmp_path, "member2") == vault._vault_service(tmp_path) + "-member2"
    from addon_forge import local_account
    made = {}
    monkeypatch.setattr(cli, "load_config", lambda path: None)
    monkeypatch.setattr(local_account, "create_member_account",
                        lambda cfg, account, character, *, slot: made.update(a=account, c=character, s=slot) or character)
    assert cli.main(["local-realm", "create-player", "--slot", "member2", "--account-name", "ForgeMember2",
                     "--character", "Raidhelper"]) == 0
    assert made == {"a": "ForgeMember2", "c": "Raidhelper", "s": "member2"}
