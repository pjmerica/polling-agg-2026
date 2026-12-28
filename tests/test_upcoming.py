"""Tests for scripts/build_upcoming.py (2026-12-27): the Next Races data file.

Edge cases first: empty and crossed books, placeholder markets, venues that fail or answer with
junk, a last file that is corrupt, polls that are hypothetical, misread or from the future, races
whose day has passed, special-election titles that are not federal seats.
"""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scrapers"))
sys.path.insert(0, str(ROOT))

import build_upcoming as B  # noqa: E402

TODAY = date(2026, 12, 27)
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------------------ prices -----
@pytest.mark.parametrize("bid,ask,last,want", [
    (0.40, 0.42, 0.39, 0.41),          # tight book: midpoint, even with a last trade outside it
    (0.30, 0.50, 0.45, 0.45),          # wide book: a last trade inside it
    (0.30, 0.50, 0.60, 0.40),          # wide book, last trade outside: midpoint up to 30 cents
    (0.10, 0.60, 0.70, None),          # 50-cent book, stale last: no price
    (0, 1, 0, None),                   # Polymarket placeholder book
    (0, 1, 0.5, 0.5),                  # nothing quoted, a real last trade: Polymarket's own fallback
    (0.0, 0.01, 0.0, 0.005),           # a longshot nobody bids on: half the ask
    (0.0, 0.06, 0.08, 0.03),           # ask only, last above it: half the ask
    (0.0, 0.06, 0.02, 0.02),           # ask only, last below it: the last
    (0.0, 0.40, None, None),           # ask only and not a longshot: no price
    (0.95, None, None, 0.95),          # bid only near certain
    (0.50, None, None, None),          # bid only, middling: no price
    (0.60, 0.40, 0.5, None),           # crossed book: a bad read
    ("0.40", "0.42", "0.41", 0.41),    # numbers as strings
    (None, None, None, None),
    ("x", float("nan"), float("inf"), None),
    (-0.1, 1.5, 2, None),              # out of range everywhere
    (True, False, None, None),         # booleans are not prices
])
def test_display_price(bid, ask, last, want):
    got = B.display_price(bid, ask, last)
    assert (got is None and want is None) or (got is not None and want is not None and abs(got - want) < 1e-9), got


# --------------------------------------------------------------------------- outcomes -----
def _kmkt(name, bid, ask, last, status="active", vol=10):
    return {"yes_sub_title": name, "yes_bid_dollars": bid, "yes_ask_dollars": ask,
            "last_price_dollars": last, "status": status, "volume_fp": vol}


def _pmkt(name, bid, ask, last, active=True, closed=False):
    return {"groupItemTitle": name, "bestBid": bid, "bestAsk": ask, "lastTradePrice": last,
            "active": active, "closed": closed, "volumeNum": 5}


def test_kalshi_outcomes_skip_settled_and_junk():
    ev = {"markets": [_kmkt("Jane Roe", 0.5, 0.52, 0.51), _kmkt("Old Guy", 0, 1, 0.99, status="finalized"),
                      _kmkt("", 0.1, 0.2, 0.1), "not a market", None, _kmkt("Bob Doe", 0, 1, 0, vol="x")]}
    outs = B.kalshi_outcomes(ev, "win")
    assert [o["name"] for o in outs] == ["Jane Roe", "Bob Doe"]
    assert outs[1]["price"] is None and outs[1]["volume"] == 0.0
    assert B.kalshi_outcomes({}, "win") == [] and B.kalshi_outcomes(None, "win") == []
    assert B.kalshi_outcomes({"markets": None}, "win") == []


def test_polymarket_placeholders_and_closed_are_dropped():
    ev = {"markets": [_pmkt("Option A", 0, 1, 0, active=False), _pmkt("Candidate B", 0, 1, 0),
                      _pmkt("Person AB", 0, 1, 0), _pmkt("Republican Party", 0.53, 0.55, 0.53),
                      _pmkt("Democrats", 0.44, 0.46, 0.45), _pmkt("Other", 0, 1, 0, active=False),
                      _pmkt("Won Already", 0.99, 1, 1, closed=True)]}
    outs = B.polymarket_outcomes(ev, "party")
    assert [o["name"] for o in outs] == ["Republican", "Democratic"]
    # outcomePrices as a JSON string is read when there is no last trade
    ev2 = {"markets": [{"groupItemTitle": "Pat Lee", "outcomePrices": '["0.3", "0.7"]', "active": True}]}
    assert B.polymarket_outcomes(ev2, "win")[0]["price"] == 0.3
    ev3 = {"markets": [{"groupItemTitle": "Pat Lee", "outcomePrices": "not json", "active": True}]}
    assert B.polymarket_outcomes(ev3, "win")[0]["price"] is None
    # an untraded market lists 50/50; with an empty book that is not a price
    ev4 = {"markets": [{"groupItemTitle": "Pat Lee", "outcomePrices": '["0.5", "0.5"]', "bestBid": 0,
                        "bestAsk": 1, "active": True}]}
    assert B.polymarket_outcomes(ev4, "win")[0]["price"] is None


def test_party_labels():
    for raw, want in [("Republican", "Republican"), ("Republican Party", "Republican"), ("GOP", "Republican"),
                      ("Democratic", "Democratic"), ("Democrats", "Democratic"), ("DFL", "Democratic"),
                      ("the Democratic party", "Democratic"), ("Independent", "Independent or other"),
                      ("James Comer", None), ("", None), ("Republican Jane", None)]:
        assert B.party_of(raw) == want, raw


def test_names_normalise():
    assert B.norm_name("Pedro Colón") == B.norm_name("Pedro Colon") == "pedro colon"
    assert B.norm_name('Charles “Bruiser” Martin Jr.') == "charles martin"
    assert B.norm_name("Robert Johnson III") == "robert johnson"
    assert B.norm_name("De'Keither Stamps") == "de keither stamps"
    assert B.norm_name(None) == "" and B.norm_name("") == ""


def test_merge_by_full_name_initial_and_unique_last_name():
    kal = [{"name": "Pedro Colón", "price": 0.92}, {"name": "Bruiser Martin", "price": 0.04},
           {"name": "Brandon Johnson", "price": 0.07}, {"name": "Robert Johnson", "price": 0.01}]
    poly = [{"name": "Pedro Colon", "price": 0.90}, {"name": 'Charles "Bruiser" Martin', "price": 0.05},
            {"name": "Johnson", "price": 0.2}, {"name": "New Person", "price": 0.02}]
    rows = {r["name"]: r for r in B.merge_outcomes(kal, poly)}
    assert rows["Pedro Colón"]["polymarket"] == 0.90
    assert rows["Bruiser Martin"]["polymarket"] == 0.05            # last name alone, unique on both sides
    assert rows["Brandon Johnson"]["polymarket"] is None           # two Johnsons: never guessed
    assert rows["Johnson"]["kalshi"] is None
    assert rows["New Person"]["kalshi"] is None
    assert len(rows) == 6


def test_merge_sorts_by_price_and_handles_empty_sides():
    rows = B.merge_outcomes([{"name": "A A", "price": None}, {"name": "B B", "price": 0.2}],
                            [{"name": "C C", "price": 0.6}])
    assert [r["name"] for r in rows] == ["C C", "B B", "A A"]
    assert B.merge_outcomes(None, None) == [] and B.merge_outcomes([], []) == []
    # the same person twice on one venue is listed once
    rows = B.merge_outcomes([{"name": "Jo Ko", "price": 0.3}, {"name": "Jo Ko", "price": 0.2}], None)
    assert len(rows) == 1
    rows = B.merge_outcomes([{"name": "Robert Johnson", "price": 0.3}, {"name": "Robert Johnson III", "price": 0.2}],
                            [{"name": "Robert Johnson III", "price": 0.25}])
    assert {r["name"]: r["polymarket"] for r in rows} == {"Robert Johnson": None, "Robert Johnson III": 0.25}


# ------------------------------------------------------------------------------- polls -----
def _table(cands, rows, cls="wikitable"):
    head = "".join(f"<th>{c}</th>" for c in ["Poll source", "Date(s) administered", "Sample size",
                                             "Margin of error", *cands, "Undecided"])
    body = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><tr>{head}</tr>{body}</table>'


PAGE = f"""
<div class="mw-heading mw-heading2"><h2>Democratic primary</h2></div>
<h3>Polling</h3>
{_table(["Ann Ay", "Bo Bee"], [["Pollster One (R)", "November 8–16, 2026", "368 (RV)", "—", "29%", "17%", "43%"],
                               ["Pollster Two", "May 12–13, 2026", "650 (LV)", "—", "40%", "14%", "45%"],
                               ["Pollster One (R)", "October 1–3, 2026", "300 (RV)", "—", "20%", "20%", "60%"]])}
<div class="mw-heading mw-heading2"><h2>Republican primary</h2></div>
<h3>Polling</h3>
{_table(["Cy Sea"], [["Pollster One (R)", "November 8–16, 2026", "469 (RV)", "—", "54%", "25%"]])}
<div class="hidden-begin mw-collapsible mw-collapsed"><div class="hidden-title">Hypothetical polling</div>
<div class="hidden-content mw-collapsible-content">
{_table(["Not Running", "Cy Sea"], [["Axis", "April 19–21, 2026", "407 (LV)", "4.9%", "14%", "46%", "38%"]])}
</div></div>
<div class="mw-heading mw-heading2"><h2>General election</h2></div>
<h3>Polling</h3>
{_table(["Ann Ay (D)", "Cy Sea (R)"], [["Pollster One (R)", "November 8–16, 2026", "1,000 (RV)", "—", "31%", "42%", "18%"],
                                       ["Future Poll", "March 1–2, 2027", "500", "—", "40%", "40%", "20%"],
                                       ["Misread", "December 1–2, 2026", "500", "—", "80%", "70%", "0%"],
                                       ["", "", "", "", "", "", ""]])}
<h4>Hypothetical polling</h4>
{_table(["Generic Republican", "Generic Democrat"], [["Tarrance", "October 27–30, 2025", "600 (RV)", "4.1%", "60%", "39%", "1%"]])}
<table class="infobox"><tr><th>Poll source</th></tr></table>
"""


def test_poll_tables_read_stage_party_and_hypothetical():
    tables = B.poll_tables(PAGE, "T")
    got = [(t["stage"], t["party"], t["hypothetical"], len(t["rows"])) for t in tables]
    assert got[0][:3] == ("primary", "DEM", False)
    assert got[1][:3] == ("primary", "REP", False)
    assert got[2][:3] == ("primary", "REP", True)           # inside the Hypothetical box
    assert got[3][:3] == ("general", "", False)
    assert got[4][2] is True                                 # under a Hypothetical heading
    assert len(tables) == 5                                  # the infobox is not a poll table


def test_average_newest_per_pollster_within_window():
    tables = B.poll_tables(PAGE, "T")
    s = B.summarize_table(tables[0], TODAY)
    # Pollster One's October poll is replaced by its November one; Pollster Two's May poll is 187
    # days older than the newest, so outside the 180-day window
    assert s["n"] == 1 and s["latest"] == "2026-11-16"
    assert [(a["name"], a["pct"]) for a in s["average"]] == [("Ann Ay", 29.0), ("Bo Bee", 17.0)]
    assert [p["in_average"] for p in s["polls"]] == [True, False, False]
    assert all(not B._NOT_A_CANDIDATE.search(a["name"]) for a in s["average"])


def test_future_and_misread_polls_are_left_out():
    s = B.summarize_table(B.poll_tables(PAGE, "T")[3], TODAY)
    assert s["n"] == 1 and [p["pollster"] for p in s["polls"]] == ["Pollster One"]
    assert {a["name"]: a["party"] for a in s["average"]} == {"Cy Sea": "R", "Ann Ay": "D"}


def test_hypothetical_and_empty_tables_give_nothing():
    tables = B.poll_tables(PAGE, "T")
    assert B.summarize_table(tables[2], TODAY) is None
    assert B.summarize_table(tables[4], TODAY) is None
    assert B.summarize_table({"rows": []}, TODAY) is None
    assert B.summarize_table({"rows": [{"candidate": "X", "implied_prob": "bad", "end_date": "1/1/26",
                                        "pollster": "P"}]}, TODAY) is None
    assert B.poll_tables("", "T") == [] and B.poll_tables(None, "T") == []
    assert B.poll_tables("<table class='wikitable'><tr><td>broken", "T") == []


def test_polls_for_matches_stage_and_party():
    tables = B.poll_tables(PAGE, "T")
    assert len(B.polls_for({"polls": {"stage": "primary", "party": "DEM"}}, tables, TODAY)) == 1
    assert len(B.polls_for({"polls": {"stage": "primary", "party": "REP"}}, tables, TODAY)) == 1
    assert len(B.polls_for({"polls": {"stage": "general"}}, tables, TODAY)) == 1
    assert B.polls_for({}, tables, TODAY) == []
    assert B.polls_for({"polls": {"stage": "primary runoff"}}, tables, TODAY) == []


# --------------------------------------------------------------------------- discovery -----
@pytest.mark.parametrize("text,seat", [
    ("Who will win the NJ-11 special election?", "US-H-NJ-11"),
    ("CA-01 Special Election", "US-H-CA-01"),
    ("VA 11 special", "US-H-VA-11"),
    ("Which Party will win the Special Election for Texas's 18th?", "US-H-TX-18"),
    ("Who will be the Democratic nominee for NJ-11 special?", "US-H-NJ-11"),
    ("nj-11-special-election-winner", "US-H-NJ-11"),
    ("Special Senate election in Ohio", "US-S-OH"),
    ("Nebraska Senate special election", "US-S-NE"),
    ("Margin of victory in the TN-07 Special Election?", None),
    ("Raw turnout in the TX-18 special election", None),
    ("Who will finish 2nd in the GA-14 Special election?", None),
    ("Who will finish second in the NJ-11 Dem special primary?", None),
    ("Florida SD-14 Special Election winner", None),
    ("Florida HD-87 Special Election winner", None),
    ("Margin of victory in the special election for Maine House of Representatives District 94?", None),
    ("Minnesota Senate special election: who will run?", None),
    ("Ohio Senate special election winner sworn in", None),
    ("Florida State Senate special election", None),
    ("Osaka City special wards referendum", None),
    ("ZZ-11 special", None),                      # not a state
    ("NJ-99 special", None),                      # no such district number
    ("", None), (None, None),
])
def test_special_seat(text, seat):
    assert B.special_seat(text) == seat


def test_seat_titles():
    assert B.seat_title("US-H-NJ-11") == "New Jersey's 11th district (special)"
    assert B.seat_title("US-H-CA-01") == "California's 1st district (special)"
    assert B.seat_title("US-H-TX-12") == "Texas's 12th district (special)"
    assert B.seat_title("US-H-GA-13") == "Georgia's 13th district (special)"
    assert B.seat_title("US-H-AZ-22") == "Arizona's 22nd district (special)"
    assert B.seat_title("US-S-MN") == "Minnesota Senate (special)"


def test_group_specials_merges_venues_by_seat_and_question():
    found = [
        {"seat": "US-H-NJ-11", "venue": "kalshi", "title": "Who will win the NJ-11 special election?", "ref": "KXNJ11SGEN-26",
         "kind": "win", "outcomes": [{"name": "Ann Ay", "price": 0.7}], "volume": 100, "date": None},
        {"seat": "US-H-NJ-11", "venue": "polymarket", "title": "NJ-11 Special Election Winner", "ref": "nj-11-special",
         "kind": "win", "outcomes": [{"name": "Ann Ay", "price": 0.72}], "volume": 50, "date": "2027-03-10"},
        {"seat": "US-H-NJ-11", "venue": "kalshi", "title": "Who will be the Democratic nominee for NJ-11 special?",
         "ref": "KXNJ11SD-26", "kind": "win", "outcomes": [{"name": "Ann Ay", "price": 0.9}], "volume": 5, "date": None},
        {"seat": "US-H-GA-14", "venue": "polymarket", "title": "GA-14 special winner", "ref": "ga-14", "kind": "win",
         "outcomes": [{"name": "X Y", "price": 0.5}], "volume": 1, "date": "2026-12-01"},   # already held
    ]
    out = B.group_specials(found, TODAY, "2026-12-27T12:00:00Z")
    assert [r["id"] for r in out] == ["us-h-nj-11"]
    r = out[0]
    assert r["auto"] is True and r["next_date"] == "2027-03-10"
    labels = {c["label"]: c for c in r["contests"]}
    assert set(labels) == {"Winner", "Democratic primary"}
    w = labels["Winner"]
    assert w["outcomes"] == [{"name": "Ann Ay", "kalshi": 0.7, "polymarket": 0.72}]
    assert w["links"] == {"kalshi": "https://kalshi.com/markets/kxnj11sgen",
                          "polymarket": "https://polymarket.com/event/nj-11-special"}


# ------------------------------------------------------------------------------- build -----
RACE = [{
    "id": "r1", "title": "Test race", "place": "Kentucky", "about": "x", "wiki": "Some page",
    "contests": [
        {"id": "primary", "label": "Democratic primary", "date": "2027-05-18", "kind": "win",
         "kalshi": "K1", "polymarket": "p1", "polls": {"stage": "primary", "party": "DEM"}},
        {"id": "general", "label": "General election", "date": "2027-11-02", "kind": "party",
         "kalshi": "K2", "polymarket": "p2", "polls": {"stage": "general"}},
        {"id": "done", "label": "Held already", "date": "2026-11-03", "kind": "win", "kalshi": "K3"},
    ],
}, {
    "id": "r2", "title": "Over", "contests": [{"id": "g", "label": "G", "date": "2026-12-26", "kalshi": "K9"}],
}]

K_EVENTS = {
    "K1": {"markets": [_kmkt("Ann Ay", 0.5, 0.52, 0.5), _kmkt("Bo Bee", 0.4, 0.44, 0.41)]},
    "K2": {"markets": [_kmkt("Republican", 0.58, 0.59, 0.58), _kmkt("Democratic", 0.4, 0.42, 0.39)]},
}
P_EVENTS = {
    "p1": {"volume": "1234.5", "markets": [_pmkt("Ann Ay", 0.49, 0.51, 0.5), _pmkt("Candidate C", 0, 1, 0)]},
    "p2": {"volume": 99, "markets": [_pmkt("Republican Party", 0.53, 0.55, 0.53), _pmkt("Democratic Party", 0.44, 0.46, 0.45)]},
}


def _fetch(kal=None, poly=None, wiki=None, dk=None, dp=None):
    def boom(*a):
        raise RuntimeError("HTTP 429")
    return {
        "kalshi": kal or (lambda t: K_EVENTS.get(t)),
        "polymarket": poly or (lambda s: P_EVENTS.get(s)),
        "wiki": wiki or (lambda t: PAGE),
        "discover_kalshi": dk or (lambda cfg: []),
        "discover_polymarket": dp or (lambda cfg: []),
        "boom": boom,
    }


def test_build_happy_path_and_past_contests_drop():
    doc, status = B.build(TODAY, NOW, _fetch(), races=RACE)
    assert [r["id"] for r in doc["races"]] == ["r1"]                 # r2's only contest has passed
    cs = doc["races"][0]["contests"]
    assert [c["id"] for c in cs] == ["primary", "general"]          # the Nov. 3 contest is gone
    prim = cs[0]
    assert prim["outcomes"][0] == {"name": "Ann Ay", "kalshi": 0.51, "polymarket": 0.5}
    assert prim["links"] == {"kalshi": "https://kalshi.com/markets/k1", "polymarket": "https://polymarket.com/event/p1"}
    assert prim["volume"] == {"kalshi": 20.0, "polymarket": 1234.5}
    assert prim["polls"] and prim["polls"][0]["average"][0]["name"] == "Ann Ay"
    assert prim["has_polls"] is True
    gen = cs[1]
    assert [o["name"] for o in gen["outcomes"]] == ["Republican", "Democratic"]
    assert doc["sources"]["kalshi"]["ok"] and status["kalshi"] == {"ok": 2, "failed": 0}   # the past contest is not read
    assert doc["races"][0]["next_date"] == "2027-05-18"
    json.loads(B.dumps(doc))                                          # valid JSON, no NaN


def test_on_election_day_the_contest_still_shows_and_until_extends_it():
    race = [{"id": "x", "title": "X", "contests": [
        {"id": "a", "label": "A", "date": "2026-12-27", "kalshi": "K1"},
        {"id": "b", "label": "B", "date": "2026-12-01", "until": "2027-01-05", "kalshi": "K1"}]}]
    doc, _ = B.build(TODAY, NOW, _fetch(), races=race)
    assert [c["id"] for c in doc["races"][0]["contests"]] == ["b", "a"]
    assert doc["races"][0]["contests"][0]["has_polls"] is False


def test_a_failed_venue_carries_its_last_prices_and_says_so():
    prev, _ = B.build(TODAY, NOW, _fetch(), races=RACE)
    later = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    f = _fetch()
    f["kalshi"] = f["boom"]
    doc, status = B.build(date(2026, 12, 28), later, f, prev=prev, races=RACE)
    prim = doc["races"][0]["contests"][0]
    assert status["kalshi"] == {"ok": 0, "failed": 2} and doc["sources"]["kalshi"]["ok"] is False
    assert prim["stale"] == {"kalshi": True}
    assert prim["as_of"]["kalshi"] == "2026-12-27T12:00:00Z" and prim["as_of"]["polymarket"] == "2026-12-28T12:00:00Z"
    assert prim["outcomes"][0]["kalshi"] == 0.51
    # with no last file the failed venue is simply absent
    doc2, _ = B.build(TODAY, NOW, f, prev=None, races=RACE)
    assert "kalshi" not in doc2["races"][0]["contests"][0]["links"]


def test_corrupt_last_file_is_ignored():
    f = _fetch()
    f["kalshi"] = f["boom"]
    for prev in (None, [], "junk", {"races": "x"}, {"races": [None, {"contests": [None, {"id": "primary"}]}]},
                 {"races": [{"id": "r1", "contests": [{"id": "primary", "outcomes": [None, {"name": 5, "kalshi": "x"}],
                                                       "as_of": "bad"}]}]}):
        doc, _ = B.build(TODAY, NOW, f, prev=prev, races=RACE)
        assert doc["races"][0]["contests"][0]["outcomes"][0]["kalshi"] is None


def test_no_such_market_and_junk_answers():
    junk = {"K1": None, "K2": {"markets": "nope"}}
    pj = {"p1": {"closed": True, "markets": [_pmkt("Ann Ay", 0.5, 0.52, 0.5)]}, "p2": {}}
    doc, status = B.build(TODAY, NOW, _fetch(kal=lambda t: junk.get(t), poly=lambda s: pj.get(s)), races=RACE)
    for c in doc["races"][0]["contests"]:
        assert c["outcomes"] == [] and c["links"] == {}
    assert status["kalshi"]["failed"] == 0                            # answered, just nothing there


def test_wikipedia_failure_keeps_last_polls():
    prev, _ = B.build(TODAY, NOW, _fetch(), races=RACE)
    f = _fetch()
    f["wiki"] = f["boom"]
    doc, status = B.build(TODAY, NOW, f, prev=prev, races=RACE)
    prim = doc["races"][0]["contests"][0]
    assert status["wikipedia"]["failed"] == 1
    assert prim["polls"] == prev["races"][0]["contests"][0]["polls"] and prim["polls_stale"] is True
    # a page that does not exist is no polls, not a failure
    doc, status = B.build(TODAY, NOW, _fetch(wiki=lambda t: None), races=RACE)
    assert status["wikipedia"]["failed"] == 0 and doc["races"][0]["contests"][0]["polls"] == []


def test_discovery_failure_keeps_last_specials():
    found = [{"seat": "US-H-NJ-11", "venue": "kalshi", "title": "Who will win the NJ-11 special election?",
              "ref": "KXNJ11SGEN-27", "kind": "win", "outcomes": [{"name": "A B", "price": 0.6}], "volume": 1, "date": None}]
    prev, _ = B.build(TODAY, NOW, _fetch(dk=lambda cfg: found), races=RACE)
    assert [s["id"] for s in prev["specials"]] == ["us-h-nj-11"]
    f = _fetch()
    f["discover_kalshi"] = f["boom"]
    doc, status = B.build(TODAY, NOW, f, prev=prev, races=RACE)
    assert status["discovery"]["failed"] == 1 and [s["id"] for s in doc["specials"]] == ["us-h-nj-11"]
    # a seat already in RACES by hand is not listed twice
    race = [dict(RACE[0], seat="US-H-NJ-11")]
    doc, _ = B.build(TODAY, NOW, _fetch(dk=lambda cfg: found), races=race)
    assert doc["specials"] == []


def test_main_writes_nothing_when_neither_venue_answers(tmp_path, monkeypatch):
    out = tmp_path / "upcoming.json"
    out.write_text('{"keep": 1}', encoding="utf-8")
    monkeypatch.setattr(B, "OUT", str(out))

    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(B, "kalshi_event", boom)
    monkeypatch.setattr(B, "polymarket_event", boom)
    monkeypatch.setattr(B, "wiki_html", lambda t: None)
    monkeypatch.setattr(B, "discover_kalshi", lambda cfg: [])
    monkeypatch.setattr(B, "discover_polymarket", lambda cfg: [])
    monkeypatch.setattr(B.time, "sleep", lambda s: None)
    assert B.main([]) == 1
    assert out.read_text(encoding="utf-8") == '{"keep": 1}'


def test_every_configured_race_is_well_formed():
    ids = set()
    for r in B.RACES:
        assert r["id"] not in ids and r["title"] and r["contests"]
        ids.add(r["id"])
        cids = set()
        for c in r["contests"]:
            assert c["id"] not in cids
            cids.add(c["id"])
            date.fromisoformat(c["date"])
            if c.get("until"):
                assert c["until"] >= c["date"]
            assert c.get("kind", "win") in ("win", "party", "advance")
            assert c.get("kalshi") or c.get("polymarket")
            assert "—" not in c["label"] and "—" not in r.get("about", "")    # no em-dashes on the site


def test_lists_and_names_stay_inside_the_site_mirrors_limits():
    # the site's pull_upcoming.py refuses more than 120 outcomes, names over 80 characters, 40 poll names
    kal = [{"name": "Person %d" % i, "price": 0.001 * (i % 7)} for i in range(300)]
    assert len(B.merge_outcomes(kal, None)) == B.MAX_OUTCOMES
    ev = {"markets": [_kmkt("A" * 500, 0.4, 0.42, 0.41)]}
    assert len(B.kalshi_outcomes(ev, "win")[0]["name"]) <= 80
    rows = [{"candidate": ("Candidate %d " % i) + "x" * 200, "implied_prob": 0.01, "end_date": "11/16/26",
             "pollster": "P", "poll_id": "p1", "party": ""} for i in range(60)]
    s = B.summarize_table({"rows": rows}, TODAY)
    assert len(s["average"]) == B.MAX_POLL_NAMES and len(s["polls"][0]["results"]) == B.MAX_POLL_NAMES
    assert all(len(a["name"]) <= 80 for a in s["average"])


def test_junk_answers_never_crash_the_build():
    # found by fuzzing (2026-12-27): a venue answering with a list, a number or text instead of an
    # event stopped the whole build with AttributeError
    for junk in ([], [1, 2], 0.5, "text", True, {"markets": {"a": 1}}, {"markets": [None, 3, "x"]}):
        doc, status = B.build(TODAY, NOW, _fetch(kal=lambda t, j=junk: j, poly=lambda s, j=junk: j), races=RACE)
        assert all(c["outcomes"] == [] for c in doc["races"][0]["contests"])
        json.loads(B.dumps(doc))


def test_market_links_hold_only_safe_characters():
    # also found by fuzzing: a '~' in a slug made a link the site's mirror refuses
    assert B.polymarket_url('a~b c/d"e') == "https://polymarket.com/event/a%7Eb%20c%2Fd%22e"
    assert B.kalshi_url("K~X-27") == "https://kalshi.com/markets/k%7Ex"
    assert B.kalshi_url("") == "" and B.polymarket_url("") == ""
