"""FR-10.28 (#171): plans of one batch with the same master_loot options keep the fixture's party."""
import json
from contextlib import contextmanager

import pytest

from addon_forge import loot_scenario
from addon_forge.loot_scenario import PartyLost
from test_browser_backend import _plan
from test_browser_batch import _run, _second
from test_third_player_loot import Realm


class Fixtures:
    """Stands in for master_loot_fixture and records how often a party formed."""

    def __init__(self, monkeypatch, lost=(), broken=(), never=False):
        self.opened, self.closed, self.rounds, self.again = [], 0, 0, 0
        self.lost, self.broken, self.never = lost, broken, never
        monkeypatch.setattr(loot_scenario, "master_loot_fixture", self.fixture)

    @contextmanager
    def fixture(self, cfg, *, rounds=1, output, **options):
        if self.never and self.opened:
            raise RuntimeError("graphical character did not join party")
        self.opened.append({"rounds": rounds, **options})

        def again(folder):
            self.again += 1
            if self.again in self.lost:
                raise PartyLost("party_lost")
            if self.again in self.broken:
                raise RuntimeError("no corpse with only item 20513")
            return {"item": 20513, "corpse_name": f"kept {self.again}", "peer": None}
        try:
            yield {"item": 20513, "corpse_name": "first", "peer": None, "again": again}
        finally:
            self.closed += 1


def _batch(tmp_path, *fixtures, **first):
    cfg, plan = _plan(tmp_path, fixtures=list(fixtures[0]), **first)
    return cfg, [plan, *(_second(tmp_path, f"ForgeExample-{n}-acceptance.json", fixtures=list(each))
                         for n, each in enumerate(fixtures[1:], 2))]


def test_three_plans_form_one_party_and_each_gets_its_own_corpse(tmp_path, monkeypatch):
    realm = Fixtures(monkeypatch)
    cfg, plans = _batch(tmp_path, *[["master_loot", "raid_group"]] * 3)
    results = _run(cfg, plans)
    assert [r["status"] for r in results] == ["passed"] * 3, results
    assert len(realm.opened) == 1 and realm.opened[0]["rounds"] == 3 and realm.closed == 1
    assert [r["fixtures"]["master_loot"]["corpse_name"] for r in results] == ["first", "kept 1", "kept 2"]
    assert [r["fixtures"]["master_loot"]["kept_party"] for r in results] == [False, True, True]
    for r in results:
        json.dumps(r["fixtures"])


def test_other_options_and_other_kinds_get_their_own_party(tmp_path, monkeypatch):
    realm = Fixtures(monkeypatch)
    lead = ["master_loot", "raid_lead"]
    cfg, plans = _batch(tmp_path, ["master_loot"], lead, lead, ["master_loot", "boe_loot"],
                        ["master_loot", "boss_loot"], ["master_loot", "boss_loot"])
    assert [r["status"] for r in _run(cfg, plans)] == ["passed"] * 6
    assert [o["rounds"] for o in realm.opened] == [1, 2, 1, 1, 1] and realm.closed == 5
    assert realm.again == 1


def test_a_plan_that_did_not_pass_never_hands_its_party_on(tmp_path, monkeypatch):
    realm = Fixtures(monkeypatch)
    cfg, plans = _batch(tmp_path, ["master_loot"], ["master_loot"],
                        checks=[{"type": "chat_contains", "value": "never said"}])
    assert [r["status"] for r in _run(cfg, plans)] == ["failed", "passed"]
    assert len(realm.opened) == 2 and realm.closed == 2 and realm.again == 0


def test_a_lost_party_is_formed_again(tmp_path, monkeypatch):
    realm = Fixtures(monkeypatch, lost={1})
    cfg, plans = _batch(tmp_path, *[["master_loot"]] * 3)
    results = _run(cfg, plans)
    assert [r["status"] for r in results] == ["passed"] * 3, results
    assert [r["fixtures"]["master_loot"]["kept_party"] for r in results] == [False, False, True]
    assert [o["rounds"] for o in realm.opened] == [3, 2] and realm.closed == 2


def test_a_party_that_cannot_be_formed_again_ends_the_plan(tmp_path, monkeypatch):
    realm = Fixtures(monkeypatch, lost={1}, never=True)
    cfg, plans = _batch(tmp_path, *[["master_loot"]] * 2)
    results = _run(cfg, plans)
    assert results[0]["status"] == "passed"
    assert results[1]["status"] == "infrastructure_error" and results[1]["stage"] == "fixture"
    assert "did not join party" in results[1]["error"] and realm.closed == 1


def test_a_kept_party_without_a_new_corpse_ends_only_that_plan(tmp_path, monkeypatch):
    realm = Fixtures(monkeypatch, broken={1})
    cfg, plans = _batch(tmp_path, *[["master_loot"]] * 3)
    results = _run(cfg, plans)
    assert [r["status"] for r in results] == ["passed", "infrastructure_error", "passed"]
    assert len(realm.opened) == 2 and realm.closed == 2


def _kept(monkeypatch, tmp_path, answer, party=2):
    realm = Realm(monkeypatch)
    sent, seen = [], realm.rpc

    def rpc(method, params, expected_pid=None):
        if params["code"] == loot_scenario.GROUP_SIZE_CODE:
            return {"ok": True, "result": party}
        return seen(method, params, expected_pid)
    realm.rpc = rpc
    monkeypatch.setattr(loot_scenario.FixturePeer, "send", lambda self, action, **args: sent.append(action) or 1)
    monkeypatch.setattr(loot_scenario.FixturePeer, "answer", lambda self, number, timeout: answer)
    return realm, sent


def test_the_bot_is_asked_for_a_new_corpse_and_the_client_opens_it(tmp_path, monkeypatch):
    realm, sent = _kept(monkeypatch, tmp_path, {"result": "ok", "item": 20513, "names": ["Forge-Beuteboss"]})
    with realm.fixture(tmp_path, rounds=2) as fixture:
        kept = fixture["again"](tmp_path / "second")
        assert sent == ["next_corpse"] and realm.accepted == [1, 2, 3], "no new invites"
        assert kept["corpse_name"] == "Forge-Beuteboss" and kept["peer"] is fixture["peer"]
        assert str(tmp_path / "second") in kept["screenshot"]
    assert realm.env["FORGE_LOOT_ROUNDS"] == "2"


@pytest.mark.parametrize("answer, party, error", [
    ({"result": "party_lost"}, 2, PartyLost), ({"result": "fixture_exited"}, 2, PartyLost),
    ({"result": "ok"}, 0, PartyLost), ({"result": "timeout"}, 2, RuntimeError)])
def test_a_changed_party_or_a_silent_bot_is_never_used(tmp_path, monkeypatch, answer, party, error):
    realm, _ = _kept(monkeypatch, tmp_path, answer, party)
    with realm.fixture(tmp_path, rounds=2) as fixture, pytest.raises(error):
        fixture["again"](tmp_path / "second")
