package main

import (
	"encoding/binary"
	"errors"
	"fmt"
	"regexp"
	"strconv"
	"testing"
)

// fakeRealm answers ".additem <id> -<count>" like AzerothCore at Forge's pin
// (HandleAddItemCommand): an ordinary player's removal is refused when the bags
// (never the bank) hold fewer copies; a GM account's takes what is there. The
// answers' counts include the bank.
type fakeRealm struct {
	name       string
	gm         bool
	bags, bank map[uint32]int
	commands   []string
}

var removalCommand = regexp.MustCompile(`^\.additem (\d+) -(\d+)$`)

func (r *fakeRealm) ask(command string, item uint32) (string, error) {
	r.commands = append(r.commands, command)
	m := removalCommand.FindStringSubmatch(command)
	if m == nil || m[1] != fmt.Sprint(item) {
		return "", fmt.Errorf("not a removal of item %d: %q", item, command)
	}
	count, _ := strconv.Atoi(m[2])
	link := "|cffffffff|Hplayer:" + r.name + "|h[" + r.name + "]|h|r"
	if !r.gm && r.bags[item] == 0 {
		return fmt.Sprintf("%s does not have itemID = %d, thus cannot be removed.", link, item), nil
	}
	if !r.gm && r.bags[item] < count {
		return fmt.Sprintf("%s does not have that many of itemID = %d, thus none were removed.", link, item), nil
	}
	fromBags := min(count, r.bags[item])
	fromBank := min(count-fromBags, r.bank[item])
	r.bags[item] -= fromBags
	if fromBank > 0 {
		r.bank[item] -= fromBank
	}
	head := fmt.Sprintf("Removed itemID = %d, amount = %d from %s (GUID: 582, online). ", item, fromBags+fromBank, link)
	if left := r.bags[item] + r.bank[item]; left > 0 {
		return head + fmt.Sprintf("Remaining: %d", left), nil
	}
	return head + "No items remaining.", nil
}

// TestItemCleanupSendsOnlyFixedRemovals needs no realm (FR-10.18, SC-014): the
// cleanup removes only the fixture's own items, with fixed commands.
func TestItemCleanupSendsOnlyFixedRemovals(t *testing.T) {
	realm := &fakeRealm{name: "Laneaa", bags: map[uint32]int{20513: 79, 17922: 1, 50415: 2}}
	for _, item := range fixtureItems {
		if _, _, err := removeCopies(realm.ask, "Laneaa", item, 1, 0); err != nil {
			t.Fatal(err)
		}
	}
	for _, command := range realm.commands {
		if m := removalCommand.FindStringSubmatch(command); m == nil || (m[1] != "20513" && m[1] != "17922") {
			t.Errorf("command %q is not a removal of a fixture item", command)
		}
	}
	if realm.bags[20513] != 0 || realm.bags[17922] != 0 || realm.bags[50415] != 2 {
		t.Errorf("bags after the cleanup = %v, want only the two 50415", realm.bags)
	}
}

// TestItemCleanupEmptiesEveryCharactersBags (FR-10.18): Laneaa's 79 crests
// stayed on 2027-01-01, because the server refuses to take 200 from a player.
func TestItemCleanupEmptiesEveryCharactersBags(t *testing.T) {
	for _, gm := range []bool{false, true} {
		for _, bags := range []int{0, 1, 2, 79, 80, 200, 500} {
			realm := &fakeRealm{name: "Laneaa", gm: gm, bags: map[uint32]int{20513: bags}}
			removed, left, err := removeCopies(realm.ask, "Laneaa", 20513, 1, 0)
			if err != nil || removed != bags || left != 0 || realm.bags[20513] != 0 {
				t.Errorf("gm=%v, %d copies: removed %d, left %d, err %v, in bags %d",
					gm, bags, removed, left, err, realm.bags[20513])
			}
			if len(realm.commands) > 3 {
				t.Errorf("gm=%v, %d copies took %d commands: %v", gm, bags, len(realm.commands), realm.commands)
			}
		}
	}
}

// TestItemCleanupWorksAroundCopiesInTheBank: the answer's count includes the
// bank, which the server never takes from a player.
func TestItemCleanupWorksAroundCopiesInTheBank(t *testing.T) {
	realm := &fakeRealm{name: "Laneaa", bags: map[uint32]int{20513: 37}, bank: map[uint32]int{20513: 20}}
	removed, _, err := removeCopies(realm.ask, "Laneaa", 20513, 1, 0)
	if err != nil || removed != 37 || realm.bags[20513] != 0 || realm.bank[20513] != 20 {
		t.Errorf("removed %d, err %v, bags %v, bank %v", removed, err, realm.bags, realm.bank)
	}
}

// TestBagSweepSurvivesStaleSavedBags (FR-10.20): the database said 5 copies.
func TestBagSweepSurvivesStaleSavedBags(t *testing.T) {
	for _, c := range []struct{ bags, removed, left int }{{5, 5, 0}, {3, 3, 0}, {0, 0, 0}, {8, 5, 3}} {
		realm := &fakeRealm{name: "Laneaa", bags: map[uint32]int{50415: c.bags}}
		removed, left, err := removeCopies(realm.ask, "Laneaa", 50415, 5, 5)
		if err != nil || removed != c.removed || left != c.left {
			t.Errorf("%d in the bags: removed %d, left %d, err %v; want %d and %d",
				c.bags, removed, left, err, c.removed, c.left)
		}
	}
}

// TestItemCleanupNeverReportsAnUnseenSuccess: no answer, another character's
// answer (the server falls back to the bot itself when nobody is selected), an
// unknown text and a removal of nothing are all errors.
func TestItemCleanupNeverReportsAnUnseenSuccess(t *testing.T) {
	link := "|cffffffff|Hplayer:Laneaa|h[Laneaa]|h|r"
	for name, answer := range map[string]string{
		"no answer":         "",
		"another character": "|cffffffff|Hplayer:Faaot|h[Faaot]|h|r does not have itemID = 20513, thus cannot be removed.",
		"unknown text":      link + " itemID = 20513 something new",
		"nothing removed":   "Removed itemID = 20513, amount = 0 from " + link + " (GUID: 582, online). Remaining: 20",
		"refuses one copy":  link + " does not have that many of itemID = 20513, thus none were removed.",
	} {
		asked := 0
		_, _, err := removeCopies(func(string, uint32) (string, error) {
			asked++
			if answer == "" {
				return "", errors.New("no answer")
			}
			return answer, nil
		}, "Laneaa", 20513, 1, 0)
		if err == nil || asked != 1 {
			t.Errorf("%s: err %v after %d commands, want an error after one", name, err, asked)
		}
	}
}

// TestSystemMessageReadsOnlySystemChat: the answers arrive as CHAT_MSG_SYSTEM.
func TestSystemMessageReadsOnlySystemChat(t *testing.T) {
	text := "Removed itemID = 20513, amount = 1"
	packet := make([]byte, 25, 80)
	packet = binary.LittleEndian.AppendUint32(packet, uint32(len(text)+1))
	packet = append(append(packet, text...), 0, 0)
	if got, ok := systemMessage(packet); !ok || got != text || removalItem(got) != 20513 {
		t.Errorf("system message = %q, %v, item %d", got, ok, removalItem(got))
	}
	if _, ok := systemMessage(packet[:40]); ok {
		t.Error("a cut packet must not count")
	}
	say := append([]byte{1}, packet[1:]...)
	if _, ok := systemMessage(say); ok {
		t.Error("a player's /say must not count as the server's answer")
	}
}
