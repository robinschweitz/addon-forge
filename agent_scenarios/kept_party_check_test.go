package main

import (
	"testing"

	"github.com/azerothcore/AzerothGhost/client"
)

// FR-10.28: a kept party is used again only in exactly the state the fixture left it in.
func TestKeptPartyMustBeUnchanged(t *testing.T) {
	fresh := func() client.GroupState {
		return client.GroupState{InGroup: true, MemberCount: 3, LeaderGUID: 1, LootMethod: client.LootMethodMasterLoot,
			LootMaster: 2, LootThresh: 2, Counter: 7,
			Members: []client.GroupMember{{Name: "Test", GUID: 2, Online: 1}, {Name: "Raidmember", GUID: 3, Online: 1}}}
	}
	want := groupSignature(fresh())
	same := fresh()
	same.Counter = 99 // the server counts its updates
	same.Members[0], same.Members[1] = same.Members[1], same.Members[0]
	if groupSignature(same) != want {
		t.Error("the same party in another order counts as changed")
	}
	for name, change := range map[string]func(*client.GroupState){
		"disbanded":     func(g *client.GroupState) { *g = client.GroupState{} },
		"member left":   func(g *client.GroupState) { g.Members = g.Members[:1]; g.MemberCount = 2 },
		"offline":       func(g *client.GroupState) { g.Members[1].Online = 0 },
		"assistant":     func(g *client.GroupState) { g.Members[1].Flags = 1 },
		"subgroup":      func(g *client.GroupState) { g.Members[1].SubGroup = 1 },
		"leader":        func(g *client.GroupState) { g.LeaderGUID = 2 },
		"raid":          func(g *client.GroupState) { g.GroupType = 2 },
		"loot method":   func(g *client.GroupState) { g.LootMethod = 3 },
		"master looter": func(g *client.GroupState) { g.LootMaster = 3 },
		"threshold":     func(g *client.GroupState) { g.LootThresh = 4 },
	} {
		g := fresh()
		change(&g)
		if groupSignature(g) == want {
			t.Errorf("%s: not noticed", name)
		}
	}
}
