package main

import (
	"reflect"
	"testing"
)

// FR-10.27: the plan's other players join in order; a bad or repeated name never reaches a GM command.
func TestPlanMembersAreCheckedNamesInOrder(t *testing.T) {
	for _, c := range []struct {
		member, member2 string
		want            []string
		ok              bool
	}{
		{"", "", nil, true},
		{"Raidmember", "", []string{"Raidmember"}, true},
		{"Raidmember", "Raidhelper", []string{"Raidmember", "Raidhelper"}, true},
		{"", "Raidhelper", nil, false},
		{"Test", "", nil, false},
		{"Raidmember", "Raidmember", nil, false},
		{"Raidmember", "Test", nil, false},
		{"Raidmember", "x .additem 1", nil, false},
		{"bad name", "", nil, false},
	} {
		got, err := planMembers("Test", c.member, c.member2)
		if (err == nil) != c.ok || !reflect.DeepEqual(got, c.want) {
			t.Errorf("planMembers(%q, %q) = %v, %v; want %v, ok=%v", c.member, c.member2, got, err, c.want, c.ok)
		}
	}
}
