"""The next races on the calendar, with market odds and polls -> docs/upcoming.json. 2026-12-27.

ezdubsanalytics.com's "Next Races" page mirrors this file (its own scripts/pull_upcoming.py), as it
mirrors the 2026 forecast. One run a day (.github/workflows/upcoming-races.yml).

What goes in:

  * RACES below: the 2027 races with markets open, chosen by hand, each split into the contests
    voters face (a party primary, a first round, the general). A contest names its Kalshi event
    and Polymarket event; either may be missing.
  * Special elections for the US House and Senate are found by themselves: every open Kalshi
    series and Polymarket event whose title says "special" and names a congressional district or
    a state's Senate seat (discover_* below). They are grouped by seat, so a Kalshi and a
    Polymarket market on the same seat share a card. A special added to RACES by hand is not
    listed twice.
  * Polls: the race's Wikipedia page, through scrapers/wikipedia_polls.py's table parser. Tables
    under a "Hypothetical polling" box and generic-ballot questions are left out. Each table is one
    matchup; its average is the newest poll from each pollster within 180 days of the table's
    newest poll, unweighted. With one or two polls that is a list of polls, and the page says so.

Prices are DISPLAY prices, one rule for both venues (display_price): the midpoint when the book is
tight, else a last trade that sits inside the book, else the midpoint of a book up to 30 cents
wide; a longshot with only an asking price is half that ask. No price is better than a made-up one,
so a 0/100 book shows none. Polymarket pads every event with inactive placeholder markets
("Candidate B", "Option A", priced 50/50); those are dropped.

Fails safe: if a venue cannot be read, the contest keeps the last file's prices for that venue and
says how old they are. If neither venue answers at all, nothing is written and the run exits 1, so
the last good file stays live.

    py scripts/build_upcoming.py            # build docs/upcoming.json
    py scripts/build_upcoming.py --dry-run  # print, write nothing
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scrapers"))

OUT = os.path.join(ROOT, "docs", "upcoming.json")
SCHEMA = 1

# ---------------------------------------------------------------------------------------------
# The races. Dates are election days (Wikipedia, checked 2026-12-27). `until` keeps a contest up
# past its date (Chicago's winner is not known until the Apr. 6 runoff if no one tops 50%).
# kind: "win" (one winner), "party" (which party wins), "advance" (top two go through, so the
#       chances add up to about 200%).
# polls: which Wikipedia tables belong to the contest, by the scraper's stage and party.
# ---------------------------------------------------------------------------------------------
RACES = [
    {
        "id": "2027-chicago-mayor",
        "title": "Chicago mayor",
        "place": "Illinois",
        "about": "Incumbent Brandon Johnson is running again. If no one wins a majority on Feb. 23, the top two meet in a runoff on April 6.",
        "wiki": "2027 Chicago mayoral election",
        "contests": [
            {"id": "first-round", "label": "First round", "date": "2027-02-23",
             "kind": "advance", "kalshi": "KXCHIMAYORADVANCE-27MAR17"},
            {"id": "winner", "label": "Winner", "date": "2027-02-23", "until": "2027-04-06",
             "kind": "win", "kalshi": "KXCHICAGOMAYOR-27", "polymarket": "2027-chicago-mayoral-election",
             "polls": {"stage": "general"}},
        ],
    },
    {
        "id": "2027-wi-supreme-court",
        "title": "Wisconsin Supreme Court",
        "place": "Wisconsin",
        "about": "A ten-year seat on the court. Justice Annette Ziegler is not running again.",
        "wiki": "2027 Wisconsin Supreme Court election",
        "contests": [
            {"id": "general", "label": "Election", "date": "2027-04-06", "kind": "win",
             "kalshi": "KXWICOURT-27", "polymarket": "2027-wisconsin-supreme-court-election-winner",
             "polls": {"stage": "general"}},
        ],
    },
    {
        "id": "2027-ky-governor",
        "title": "Kentucky governor",
        "place": "Kentucky",
        "about": "Democrat Andy Beshear is term-limited.",
        "wiki": "2027 Kentucky gubernatorial election",
        "contests": [
            {"id": "dem-primary", "label": "Democratic primary", "date": "2027-05-18", "kind": "win",
             "kalshi": "KXGOVKYNOMD-27", "polymarket": "kentucky-governor-democratic-primary-winner-2027",
             "polls": {"stage": "primary", "party": "DEM"}},
            {"id": "rep-primary", "label": "Republican primary", "date": "2027-05-18", "kind": "win",
             "kalshi": "KXGOVKYNOMR-27", "polymarket": "kentucky-governor-republican-primary-winner-2027",
             "polls": {"stage": "primary", "party": "REP"}},
            {"id": "general", "label": "General election", "date": "2027-11-02", "kind": "party",
             "kalshi": "GOVPARTYKY-27", "polymarket": "kentucky-governor-election-winner-2027-20260803161502425",
             "polls": {"stage": "general"}},
        ],
    },
    {
        "id": "2027-ms-governor",
        "title": "Mississippi governor",
        "place": "Mississippi",
        "about": "Republican Tate Reeves is term-limited.",
        "wiki": "2027 Mississippi gubernatorial election",
        "contests": [
            {"id": "rep-primary", "label": "Republican primary", "date": "2027-08-03", "kind": "win",
             "polymarket": "2027-mississippi-governor-republican-nominee",
             "polls": {"stage": "primary", "party": "REP"}},
            {"id": "dem-primary", "label": "Democratic primary", "date": "2027-08-03", "kind": "win",
             "polymarket": "2027-mississippi-governor-democratic-nominee",
             "polls": {"stage": "primary", "party": "DEM"}},
            {"id": "general", "label": "General election", "date": "2027-11-02", "kind": "party",
             "kalshi": "GOVPARTYMS-27", "polymarket": "2027-mississippi-governor-election-winner",
             "polls": {"stage": "general"}},
        ],
    },
    {
        "id": "2027-mn-senate-special",
        "title": "Minnesota Senate (special)",
        "place": "Minnesota",
        "about": "Fills the rest of the term Amy Klobuchar won in 2024.",
        "wiki": "2027 United States Senate special election in Minnesota",
        "seat": "US-S-MN",
        "contests": [
            {"id": "dem-primary", "label": "DFL primary", "date": "2027-08-10", "kind": "win",
             "polymarket": "2027-minnesota-senate-democratic-nominee",
             "polls": {"stage": "primary", "party": "DEM"}},
            {"id": "rep-primary", "label": "Republican primary", "date": "2027-08-10", "kind": "win",
             "polymarket": "2027-minnesota-senate-republican-nominee",
             "polls": {"stage": "primary", "party": "REP"}},
            {"id": "general", "label": "General election", "date": "2027-11-02", "kind": "party",
             "polymarket": "2027-minnesota-senate-special-election-winner",
             "polls": {"stage": "general"}},
        ],
    },
    {
        "id": "2027-la-governor",
        "title": "Louisiana governor",
        "place": "Louisiana",
        "about": "Republican Jeff Landry can seek a second term. Every candidate runs in one primary on Oct. 9; if no one wins a majority, the top two meet on Nov. 20.",
        "wiki": "2027 Louisiana gubernatorial election",
        "contests": [
            {"id": "primary", "label": "Primary", "date": "2027-10-09", "kind": "advance",
             "kalshi": "KXLAGOVADVANCE-27OCT09"},
            {"id": "general", "label": "Winner", "date": "2027-10-09", "until": "2027-11-20", "kind": "party",
             "kalshi": "GOVPARTYLA-27", "polymarket": "2027-louisiana-governor-election-winner",
             "polls": {"stage": "general"}},
        ],
    },
]

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming",
}
STATE_BY_NAME = {v.lower(): k for k, v in STATE_NAMES.items()}

POLL_WINDOW_DAYS = 180
# The site's mirror refuses a file past these (its scripts/pull_upcoming.py), so stay inside them.
MAX_OUTCOMES = 100
MAX_NAME = 80
MAX_POLL_NAMES = 30
WIKI_UA = "upcoming-races-builder/1.0 (polling aggregator; python urllib)"


# ------------------------------------------------------------------------------- prices -----
def _num(v):
    """A finite float in [0, 1], or None. Venues send numbers, strings, "", None."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")) or f < 0 or f > 1:
        return None
    return f


def display_price(bid, ask, last):
    """One display price from a book and a last trade, or None. See the module docstring."""
    b, a, t = _num(bid), _num(ask), _num(last)
    if b is not None and b <= 0:
        b = None                      # a zero bid is no bid
    if a is not None and a >= 1:
        a = None                      # an ask of 1.00 is no ask
    if t is not None and not (0 < t < 1):
        t = None
    if b is not None and a is not None and a < b:
        return None                   # crossed book: a bad read, not a price
    if b is not None and a is not None:
        spread = a - b
        if spread <= 0.10:
            return round((a + b) / 2, 4)
        if t is not None and b <= t <= a:
            return round(t, 4)
        if spread <= 0.30:
            return round((a + b) / 2, 4)
        return None
    if a is not None:                 # asks only: a longshot nobody bids on
        if t is not None and t <= a:
            return round(t, 4)
        return round(a / 2, 4) if a <= 0.10 else None
    if b is not None:                 # bids only: worth at least the bid
        if t is not None and t >= b:
            return round(t, 4)
        return round(b, 4) if b >= 0.90 else None
    return round(t, 4) if t is not None else None   # no book at all: the last trade, as both venues show


# -------------------------------------------------------------------------------- names -----
_PLACEHOLDER = re.compile(r"^(?:option|candidate|person|party|individual)\s+[a-z]{1,2}$", re.I)
_SUFFIX = re.compile(r"\b(?:jr|sr|ii|iii|iv)\b\.?", re.I)


def norm_name(s: str) -> str:
    """'Charles “Bruiser” Martin Jr.' -> 'charles martin'. Accents, quotes, nicknames, suffixes,
    punctuation and case go."""
    s = str(s or "")
    s = re.sub(r"[\"“”„][^\"“”„]*[\"“”„]", " ", s)        # "nickname" (before the quotes are stripped)
    s = re.sub(r"\([^)]*\)", " ", s)                      # (D), (nickname)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = _SUFFIX.sub(" ", s)
    s = re.sub(r"[^A-Za-z ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def party_of(label: str) -> str | None:
    """'Republican Party' / 'Republicans' / 'GOP' -> 'Republican'; 'DFL', 'Democrats' ->
    'Democratic'; None for a person."""
    l = (label or "").strip().lower()
    if re.fullmatch(r"(?:the )?(?:republican|republicans|gop)(?: party)?", l):
        return "Republican"
    if re.fullmatch(r"(?:the )?(?:democratic|democrat|democrats|dfl|democratic-farmer-labor)(?: party)?", l):
        return "Democratic"
    if re.fullmatch(r"(?:an? )?(?:independent|independents|third party|another party|other party)(?: candidate)?", l):
        return "Independent or other"
    return None


def outcome_label(raw: str, kind: str) -> str:
    raw = re.sub(r"\s+", " ", str(raw or "")).strip()[:MAX_NAME].strip()
    if kind == "party":
        return party_of(raw) or raw
    if raw.lower() in ("other", "another candidate", "someone else", "field"):
        return "Another candidate"
    return raw


# ------------------------------------------------------------------------------ venues -----
def kalshi_outcomes(event: dict, kind: str) -> list[dict]:
    """[{name, price, volume}] for the active markets of a Kalshi event (v2, nested markets)."""
    out = []
    for m in _markets(event):
        if not isinstance(m, dict) or str(m.get("status") or "").lower() not in ("active", "open"):
            continue
        name = outcome_label(m.get("yes_sub_title") or m.get("subtitle") or m.get("title"), kind)
        if not name:
            continue
        p = display_price(m.get("yes_bid_dollars"), m.get("yes_ask_dollars"), m.get("last_price_dollars"))
        vol = m.get("volume_fp", m.get("volume"))
        try:
            vol = max(0.0, float(vol))
        except (TypeError, ValueError):
            vol = 0.0
        out.append({"name": name, "price": p, "volume": vol})
    return out


def _markets(event) -> list:
    """An event's markets, or [] for anything that is not an event with a list of markets."""
    if not isinstance(event, dict):
        return []
    ms = event.get("markets")
    return ms if isinstance(ms, list) else []


def _json_list(v):
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        try:
            x = json.loads(v)
            return x if isinstance(x, list) else []
        except ValueError:
            return []
    return []


def polymarket_outcomes(event: dict, kind: str) -> list[dict]:
    """[{name, price, volume}] for the live markets of a Polymarket event. Each market is one
    outcome's Yes/No; placeholders and closed markets are dropped."""
    out = []
    for m in _markets(event):
        if not isinstance(m, dict) or m.get("active") is False or m.get("closed") is True:
            continue
        raw = m.get("groupItemTitle") or m.get("question") or ""
        if not str(raw).strip() or _PLACEHOLDER.match(str(raw).strip()):
            continue
        last = m.get("lastTradePrice")
        if last is None and m.get("bestBid") is None and m.get("bestAsk") is None:
            # no book and no trade fields at all: the listed price. (An empty 0/1 book with no trade
            # keeps no price: its listed price is the 50/50 an untraded market starts at.)
            prices = _json_list(m.get("outcomePrices"))
            last = prices[0] if prices else None
        p = display_price(m.get("bestBid"), m.get("bestAsk"), last)
        try:
            vol = max(0.0, float(m.get("volumeNum", m.get("volume")) or 0))
        except (TypeError, ValueError):
            vol = 0.0
        out.append({"name": outcome_label(raw, kind), "price": p, "volume": vol})
    return out


def _exact(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip().lower())


def _keys(name: str):
    """Match keys, strictest first: the name as written, normalised, last name + first initial,
    last name."""
    n = norm_name(name)
    toks = n.split()
    if not toks:
        return _exact(name), n, "", ""
    return _exact(name), n, (toks[-1] + " " + toks[0][0]) if len(toks) > 1 else toks[0], toks[-1]


def merge_outcomes(kal: list[dict] | None, poly: list[dict] | None) -> list[dict]:
    """Line up the same candidate (or party) across venues. The name as written first, then the
    normalised full name, then last name and first initial, then last name alone, each only when it
    is unique on both sides (two Johnsons are never merged on 'Johnson')."""
    kal = [dict(o) for o in (kal or []) if o.get("name")]
    poly = [dict(o) for o in (poly or []) if o.get("name")]
    rows = [{"name": o["name"], "kalshi": o.get("price"), "polymarket": None} for o in kal]
    used = set()
    for level in range(4):
        idx = {}
        for i, r in enumerate(rows):
            if r.get("_matched"):
                continue
            idx.setdefault(_keys(r["name"])[level], []).append(i)
        pk = {}
        for j, o in enumerate(poly):
            if j not in used:
                pk.setdefault(_keys(o["name"])[level], []).append(j)
        for key, js in pk.items():
            if not key or len(js) != 1 or len(idx.get(key, [])) != 1:
                continue
            i, j = idx[key][0], js[0]
            rows[i]["polymarket"] = poly[j].get("price")
            rows[i]["_matched"] = True
            used.add(j)
    for j, o in enumerate(poly):
        if j not in used:
            rows.append({"name": o["name"], "kalshi": None, "polymarket": o.get("price")})
    for r in rows:
        r.pop("_matched", None)
    # the same name twice (two markets for one person): keep the first. Exact names only, case and
    # spacing aside: "Robert Johnson" and "Robert Johnson III" are two people.
    seen, out = set(), []
    for r in rows:
        k = _exact(r["name"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)

    def best(r):
        vals = [v for v in (r["kalshi"], r["polymarket"]) if v is not None]
        return sum(vals) / len(vals) if vals else -1
    out.sort(key=lambda r: (-best(r), r["name"]))
    return out[:MAX_OUTCOMES]


# ------------------------------------------------------------------------------- polls -----
def _hypothetical(el) -> bool:
    for a in el.parents:
        if getattr(a, "name", None) != "div":
            continue
        cls = " ".join(a.get("class") or [])
        if "hidden-begin" in cls or "mw-collapsible" in cls:
            title = a.find(class_=re.compile(r"hidden-title|mw-collapsible-toggle")) or a
            if "hypothetical" in title.get_text(" ", strip=True)[:200].lower():
                return True
    return False


def poll_tables(html: str, race_id: str) -> list[dict]:
    """Every polling table on a race page: {stage, party, hypothetical, rows}. Rows are
    wikipedia_polls.parse_poll_table's (one per poll x candidate)."""
    from bs4 import BeautifulSoup
    import wikipedia_polls as W

    soup = BeautifulSoup(html or "", "html.parser")
    out = []
    stage, party, hypo_heading = "general", "", False
    for el in soup.find_all(["h2", "h3", "h4", "h5", "table"]):
        if el.name != "table":
            text = el.get_text(" ", strip=True)
            s, p = W.infer_section_context(text)
            if el.name == "h2":
                stage, party = (s or "general"), p
            elif s:
                stage, party = s, p
            elif p:
                party = p
            hypo_heading = "hypothetical" in text.lower()
            continue
        if "wikitable" not in (el.get("class") or []):
            continue
        try:
            rows = W.parse_poll_table(el, race_id, stage, default_party=party)
        except Exception as e:                          # one odd table never stops the page
            print(f"    WARN: {race_id}: unreadable poll table skipped ({type(e).__name__})")
            continue
        if not rows:
            continue
        out.append({"stage": stage, "party": party, "hypothetical": hypo_heading or _hypothetical(el),
                    "rows": rows})
    return out


_NOT_A_CANDIDATE = re.compile(r"generic|other|undecided|someone else|not sure|unsure|would not vote|"
                              r"wouldn't vote|refused|none of|\bnone\b|don't know|no one", re.I)
_PARTY_ABBR = {"DEM": "D", "REP": "R", "IND": "I"}


def _iso(d: str) -> str | None:
    for fmt in ("%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(d), fmt).date().isoformat()
        except (TypeError, ValueError):
            pass
    return None


def summarize_table(table: dict, today: date) -> dict | None:
    """One matchup: the polls in it and their average (see the module docstring). None when the
    table holds no usable poll."""
    if table.get("hypothetical"):
        return None
    polls = {}
    for r in table.get("rows") or []:
        name = str(r.get("candidate") or "").strip()[:MAX_NAME].strip()
        if not name or _NOT_A_CANDIDATE.search(name):
            continue
        end = _iso(r.get("end_date"))
        try:
            pct = round(float(r.get("implied_prob")) * 100, 1)
        except (TypeError, ValueError):
            continue
        if not end or not (0 <= pct <= 100) or end > today.isoformat():
            continue
        pid = r.get("poll_id") or (r.get("pollster"), end)
        p = polls.setdefault(pid, {"pollster": str(r.get("pollster") or "").strip()[:120], "end": end,
                                   "partisan": str(r.get("partisan") or "")[:1],
                                   "sample": int(r["sample_size"]) if isinstance(r.get("sample_size"), (int, float)) and r["sample_size"] == r["sample_size"] else None,
                                   "population": str(r.get("population") or "")[:2], "results": {}})
        if name not in p["results"]:
            p["results"][name] = {"pct": pct, "party": _PARTY_ABBR.get(r.get("party") or "", "")}
    polls = [p for p in polls.values() if p["results"] and p["pollster"]]
    if not polls:
        return None
    # a poll whose shares add up past 100 was misread (a column shifted); leave it out
    polls = [p for p in polls if sum(x["pct"] for x in p["results"].values()) <= 101]
    if not polls:
        return None
    polls.sort(key=lambda p: p["end"], reverse=True)
    newest = date.fromisoformat(polls[0]["end"])
    use, seen = [], set()
    for p in polls:
        if (newest - date.fromisoformat(p["end"])).days > POLL_WINDOW_DAYS:
            continue
        k = p["pollster"].lower()
        if k in seen:
            continue
        seen.add(k)
        use.append(p)
    names = []
    for p in use:
        for n in p["results"]:
            if n not in names:
                names.append(n)
    avg = []
    for n in names:
        vals = [p["results"][n]["pct"] for p in use if n in p["results"]]
        party = next((p["results"][n]["party"] for p in use if n in p["results"] and p["results"][n]["party"]), "")
        avg.append({"name": n, "party": party, "pct": round(sum(vals) / len(vals), 1), "n": len(vals)})
    avg.sort(key=lambda x: (-x["pct"], x["name"]))
    avg = avg[:MAX_POLL_NAMES]
    return {
        "stage": table.get("stage") or "general",
        "party": table.get("party") or "",
        "average": avg,
        "n": len(use),
        "latest": use[0]["end"],
        "polls": [{**{k: p[k] for k in ("pollster", "end", "partisan", "sample", "population")},
                   "in_average": any(p is u for u in use),
                   "results": [{"name": n, "pct": v["pct"], "party": v["party"]}
                               for n, v in list(p["results"].items())[:MAX_POLL_NAMES]]}
                  for p in polls[:12]],
    }


def polls_for(contest: dict, tables: list[dict], today: date) -> list[dict]:
    want = contest.get("polls")
    if not want:
        return []
    out = []
    for t in tables:
        if (t.get("stage") or "general") != want.get("stage", "general"):
            continue
        if want.get("party") and t.get("party") != want["party"]:
            continue
        s = summarize_table(t, today)
        if s:
            out.append(s)
    out.sort(key=lambda s: (s["latest"], s["n"]), reverse=True)
    return out[:4]


# --------------------------------------------------------------------------- discovery -----
_DISCOVER_SKIP = re.compile(
    r"margin|\bmov\b|turnout|second|\b2nd\b|finish|outright|exact|who will run|announce|sworn|\bdate\b|when will|called|recount|"
    r"referendum|wards|legislat|state (?:house|senate)|\b[SHL]D-?\d|house of representatives district|"
    r"assembly|delegates|council|mayor|combo|closer|larger|resign|vacan", re.I)


def special_seat(text: str) -> str | None:
    """'Who will win the NJ-11 special election?' -> 'US-H-NJ-11'; 'Texas's 18th' -> 'US-H-TX-18';
    'Minnesota Senate special' -> 'US-S-MN'. None when no federal seat is named."""
    t = str(text or "")
    if _DISCOVER_SKIP.search(t):
        return None
    m = re.search(r"\b([A-Z]{2})[- ]?0?(\d{1,2})\b", t)
    if m and m.group(1) in STATE_NAMES and 1 <= int(m.group(2)) <= 52:
        return f"US-H-{m.group(1)}-{int(m.group(2)):02d}"
    m = re.search(r"\b([a-z]{2})-0?(\d{1,2})\b", t)          # slugs: nj-11-special-election
    if m and m.group(1).upper() in STATE_NAMES and 1 <= int(m.group(2)) <= 52 and "special" in t.lower():
        return f"US-H-{m.group(1).upper()}-{int(m.group(2)):02d}"
    names = "|".join(sorted((re.escape(n) for n in STATE_NAMES.values()), key=len, reverse=True))
    m = re.search(rf"\b({names})(?:'s|’s)? (\d{{1,2}})(?:st|nd|rd|th)\b", t, re.I)
    if m:
        return f"US-H-{STATE_BY_NAME[m.group(1).lower()]}-{int(m.group(2)):02d}"
    if re.search(r"\bsenate\b", t, re.I):
        m = re.search(rf"\b({names})\b", t, re.I)
        if m:
            return f"US-S-{STATE_BY_NAME[m.group(1).lower()]}"
    return None


def seat_title(seat: str) -> str:
    parts = seat.split("-")
    st = STATE_NAMES.get(parts[2], parts[2])
    if parts[1] == "S":
        return f"{st} Senate (special)"
    n = int(parts[3])
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{st}'s {n}{suf} district (special)"


def contest_kind(title: str, outcomes: list[dict]) -> str:
    if re.search(r"advance|runoff spot|top two", title or "", re.I):
        return "advance"
    names = [o["name"] for o in outcomes]
    if names and all(party_of(n) for n in names):
        return "party"
    return "win"


def contest_label(title: str) -> str:
    t = (title or "").lower()
    if re.search(r"democratic|\bdfl\b", t) and re.search(r"nominee|primary", t):
        return "Democratic primary"
    if re.search(r"republican|\bgop\b", t) and re.search(r"nominee|primary", t):
        return "Republican primary"
    if "advance" in t:
        return "Who makes the runoff"
    if "runoff" in t:
        return "Runoff"
    return "Winner"


# ------------------------------------------------------------------------------ network -----
def kalshi_event(ticker: str) -> dict | None:
    """A Kalshi event with nested markets, or None if Kalshi has no such event (404). Raises on
    any other failure, so the caller can tell 'no market' from 'could not read'."""
    from scrapers import kalshi as K
    try:
        d = K._get(f"/events/{urllib.parse.quote(ticker)}", {"with_nested_markets": "true"})
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    ev = d.get("event") if isinstance(d, dict) else None
    if not isinstance(ev, dict):
        return None
    if not ev.get("markets") and isinstance(d.get("markets"), list):
        ev = {**ev, "markets": d["markets"]}
    return ev


def polymarket_event(slug: str) -> dict | None:
    from scrapers import polymarket as P
    d = P._get("/events", {"slug": slug})
    if isinstance(d, list) and d and isinstance(d[0], dict):
        return d[0]
    return None


def discover_kalshi(config_tickers: set[str], sleep=1.1) -> list[dict]:
    """[{seat, title, event_ticker, series, kind, outcomes, volume}] for open special-election
    events not already in RACES."""
    from scrapers import kalshi as K
    found = []
    for s in K.fetch_all_series():
        if not isinstance(s, dict):
            continue
        title, ticker = str(s.get("title") or ""), str(s.get("ticker") or "")
        if "special" not in (title + " " + ticker).lower():
            continue
        if not special_seat(title) and not special_seat(ticker):
            continue
        time.sleep(sleep)
        d = K._get("/events", {"series_ticker": ticker, "status": "open", "with_nested_markets": "true", "limit": "50"})
        evs = d.get("events") if isinstance(d, dict) else None
        for ev in evs if isinstance(evs, list) else []:
            if not isinstance(ev, dict):
                continue
            et = str(ev.get("event_ticker") or "")
            if not et or et in config_tickers:
                continue
            ev_title = str(ev.get("title") or "")
            seat = special_seat(ev_title) or special_seat(title) or special_seat(ticker)
            if not seat:
                continue
            kind0 = contest_kind(ev_title or title, [])
            outs = kalshi_outcomes(ev, kind0)
            kind = contest_kind(ev_title or title, outs)
            if kind != kind0:
                outs = kalshi_outcomes(ev, kind)
            if not any(o["price"] is not None for o in outs):
                continue
            found.append({"seat": seat, "venue": "kalshi", "title": ev_title or title, "ref": et,
                          "series": ticker, "kind": kind, "outcomes": outs,
                          "volume": sum(o["volume"] for o in outs), "date": None})
    return found


def discover_polymarket(config_slugs: set[str]) -> list[dict]:
    from scrapers import polymarket as P
    found, seen = [], set()
    for q in ("special election", "special primary", "special house election", "special senate election"):
        d = P._get("/public-search", {"q": q, "events_status": "active", "limit_per_type": "50"})
        evs = d.get("events") if isinstance(d, dict) else None
        for ev in evs if isinstance(evs, list) else []:
            if not isinstance(ev, dict):
                continue
            slug = str(ev.get("slug") or "")
            if not slug or slug in seen or slug in config_slugs or ev.get("closed") is True:
                continue
            seen.add(slug)
            title = str(ev.get("title") or "")
            if "special" not in (title + " " + slug).lower():
                continue
            seat = special_seat(title) or special_seat(slug)
            if not seat:
                continue
            full = polymarket_event(slug)                # search results can carry partial markets
            full = full if isinstance(full, dict) else ev
            kind0 = contest_kind(title, [])
            outs = polymarket_outcomes(full, kind0)
            kind = contest_kind(title, outs)
            if kind != kind0:
                outs = polymarket_outcomes(full, kind)
            if not any(o["price"] is not None for o in outs):
                continue
            found.append({"seat": seat, "venue": "polymarket", "title": title, "ref": slug, "kind": kind,
                          "outcomes": outs, "volume": _vol(ev.get("volume")), "date": pm_date(ev.get("endDate"))})
    return found


def _vol(v) -> float:
    try:
        f = float(v)
        return f if f == f and f >= 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def pm_date(end: str | None) -> str | None:
    """Polymarket ends an election event at 23:59 Eastern on election day, i.e. 03:59 or 04:59
    UTC the next morning. Back to the Eastern date."""
    try:
        dt = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt.astimezone(timezone.utc) - timedelta(hours=5)).date().isoformat()


def wiki_html(title: str, tries: int = 4) -> str | None:
    """A Wikipedia page's HTML through the parse API (polite UA, honours 429 Retry-After). None if
    the page does not exist; raises if it cannot be read."""
    url = ("https://en.wikipedia.org/w/api.php?action=parse&format=json&formatversion=2&redirects=1"
           "&prop=text&page=" + urllib.parse.quote(title))
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": WIKI_UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.loads(r.read())
            if "error" in d:
                if d["error"].get("code") == "missingtitle":
                    return None
                raise RuntimeError(d["error"].get("code") or "parse error")
            return d["parse"]["text"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                wait = e.headers.get("Retry-After") if e.headers else None
                try:
                    wait = min(60, max(2, int(wait)))
                except (TypeError, ValueError):
                    wait = 5 * (2 ** i)
                time.sleep(wait)
                continue
            raise
        except urllib.error.URLError:
            if i < tries - 1:
                time.sleep(5 * (2 ** i))
                continue
            raise
    raise RuntimeError("wikipedia: out of retries")


# ------------------------------------------------------------------------------- build -----
def _path_part(s: str) -> str:
    """One URL path segment in letters, digits, '-', '_', '.' and %-escapes only (the site's mirror
    accepts nothing else in a market link)."""
    return urllib.parse.quote(str(s or ""), safe="").replace("~", "%7E")


def kalshi_url(event_ticker: str) -> str:
    series = str(event_ticker or "").split("-")[0].lower()
    return f"https://kalshi.com/markets/{_path_part(series)}" if series else ""


def polymarket_url(slug: str) -> str:
    return f"https://polymarket.com/event/{_path_part(slug)}" if slug else ""


def wiki_url(title: str) -> str:
    return "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")) if title else ""


def _now_iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _prev_index(prev: dict | None) -> dict:
    """(race id, contest id) -> contest, from the last file. Anything malformed is ignored."""
    out = {}
    if not isinstance(prev, dict):
        return out
    for key in ("races", "specials"):
        for r in prev.get(key) or []:
            if not isinstance(r, dict):
                continue
            for c in r.get("contests") or []:
                if isinstance(c, dict) and isinstance(c.get("outcomes"), list):
                    out[(r.get("id"), c.get("id"))] = c
    return out


def _carry(prev_c: dict | None, venue: str) -> tuple[list[dict] | None, str | None]:
    """The last file's prices for one venue in one contest, and when they were read."""
    if not prev_c:
        return None, None
    outs = [{"name": o.get("name"), "price": _num(o.get(venue))} for o in prev_c.get("outcomes") or []
            if isinstance(o, dict) and isinstance(o.get("name"), str) and _num(o.get(venue)) is not None]
    as_of = (prev_c.get("as_of") or {}).get(venue) if isinstance(prev_c.get("as_of"), dict) else None
    return (outs or None), as_of


def build_contest(race_id: str, cfg: dict, fetch, tables, today: date, now_iso: str, prev_c: dict | None,
                  status: dict) -> dict:
    kind = cfg.get("kind", "win")
    venues = {}
    links, as_of, volume, stale = {}, {}, {}, {}
    for venue, ref_key, getter, parse, url in (
            ("kalshi", "kalshi", fetch["kalshi"], kalshi_outcomes, kalshi_url),
            ("polymarket", "polymarket", fetch["polymarket"], polymarket_outcomes, polymarket_url)):
        ref = cfg.get(ref_key)
        if not ref:
            continue
        try:
            ev = getter(ref)
            status[venue]["ok"] += 1
        except Exception as e:                                       # could not read: carry the last prices
            status[venue]["failed"] += 1
            print(f"  WARN: {venue} {ref}: {type(e).__name__}: {str(e)[:120]}")
            outs, when = _carry(prev_c, venue)
            if outs:
                venues[venue] = outs
                as_of[venue] = when
                stale[venue] = True
                links[venue] = url(ref)
            continue
        if ev is None:
            continue                                                  # no such market (any more)
        if not isinstance(ev, dict):                                  # an answer, but not an event
            print(f"  WARN: {venue} {ref}: unreadable answer ({type(ev).__name__})")
            continue
        if venue == "polymarket" and ev.get("closed") is True:
            continue
        outs = parse(ev, kind)
        if not outs:
            continue
        venues[venue] = outs
        links[venue] = url(ref)
        as_of[venue] = now_iso
        traded = sum(o.get("volume") or 0 for o in outs)       # Kalshi: contracts; Polymarket: dollars
        if venue == "polymarket":
            traded = _vol(ev.get("volume")) or traded
        volume[venue] = round(traded, 2)
    merged = merge_outcomes(venues.get("kalshi"), venues.get("polymarket"))
    return {
        "id": cfg["id"],
        "label": cfg.get("label") or "Winner",
        "date": cfg.get("date"),
        "until": cfg.get("until") or cfg.get("date"),
        "kind": kind,
        "outcomes": merged,
        "links": links,
        "as_of": as_of,
        "stale": stale,
        "volume": volume,
        "polls": polls_for(cfg, tables, today),
        "has_polls": bool(cfg.get("polls")),       # the page says "no polls yet" only where polls belong
    }


def _live(contest: dict, today: date) -> bool:
    until = contest.get("until") or contest.get("date")
    if not until:
        return True
    try:
        return date.fromisoformat(until) >= today
    except ValueError:
        return True


def build(today: date, now: datetime, fetch: dict, prev: dict | None = None, races=None,
          discover: bool = True) -> tuple[dict, dict]:
    """The file, and a status dict {venue: {ok, failed}}. `fetch` holds the network calls
    (kalshi, polymarket, wiki, discover_kalshi, discover_polymarket) so tests can stand in."""
    races = RACES if races is None else races
    now_iso = _now_iso(now)
    status = {"kalshi": {"ok": 0, "failed": 0}, "polymarket": {"ok": 0, "failed": 0},
              "wikipedia": {"ok": 0, "failed": 0}, "discovery": {"ok": 0, "failed": 0}}
    prev_idx = _prev_index(prev)
    prev_polls = {}
    if isinstance(prev, dict):
        for r in prev.get("races") or []:
            if isinstance(r, dict):
                for c in r.get("contests") or []:
                    if isinstance(c, dict) and isinstance(c.get("polls"), list):
                        prev_polls[(r.get("id"), c.get("id"))] = c["polls"]
    out_races = []
    for race in races:
        contests_cfg = [c for c in race["contests"] if _live(c, today)]
        if not contests_cfg:
            continue
        tables, polls_stale = [], False
        if race.get("wiki") and any(c.get("polls") for c in contests_cfg):
            try:
                html = fetch["wiki"](race["wiki"])
                status["wikipedia"]["ok"] += 1
                tables = poll_tables(html, race["id"]) if html else []
            except Exception as e:
                status["wikipedia"]["failed"] += 1
                polls_stale = True
                print(f"  WARN: wikipedia {race['wiki']}: {type(e).__name__}: {str(e)[:120]}")
        contests = []
        for c in contests_cfg:
            built = build_contest(race["id"], c, fetch, tables, today, now_iso, prev_idx.get((race["id"], c["id"])), status)
            if polls_stale:
                built["polls"] = prev_polls.get((race["id"], c["id"])) or []
                built["polls_stale"] = True
            contests.append(built)
        contests.sort(key=lambda c: (c.get("date") or "9999", c.get("until") or ""))
        out_races.append({
            "id": race["id"], "title": race["title"], "place": race.get("place", ""),
            "about": race.get("about", ""), "wiki_url": wiki_url(race.get("wiki", "")),
            "next_date": contests[0].get("date"), "contests": contests, "auto": False,
        })
    out_races.sort(key=lambda r: (r.get("next_date") or "9999", r["title"]))

    specials = []
    if discover:
        cfg_k = {c.get("kalshi") for r in races for c in r["contests"] if c.get("kalshi")}
        cfg_p = {c.get("polymarket") for r in races for c in r["contests"] if c.get("polymarket")}
        cfg_seats = {r.get("seat") for r in races if r.get("seat")}
        found, failed = [], False
        for name in ("discover_kalshi", "discover_polymarket"):
            try:
                found += fetch[name](cfg_k if name == "discover_kalshi" else cfg_p)
                status["discovery"]["ok"] += 1
            except Exception as e:
                failed = True
                status["discovery"]["failed"] += 1
                print(f"  WARN: {name}: {type(e).__name__}: {str(e)[:120]}")
        specials = group_specials([f for f in found if f["seat"] not in cfg_seats], today, now_iso)
        if failed and isinstance(prev, dict):
            have = {s["id"] for s in specials}
            for s in prev.get("specials") or []:                       # keep what the failed half found last time
                if isinstance(s, dict) and s.get("id") not in have and isinstance(s.get("contests"), list) \
                        and any(_live(c, today) for c in s["contests"] if isinstance(c, dict)):
                    specials.append(s)
            specials.sort(key=lambda r: (r.get("next_date") or "9999", r.get("title") or ""))
    return {
        "schema": SCHEMA,
        "generated_at": now_iso,
        "sources": {k: {"ok": v["failed"] == 0, "read": v["ok"], "failed": v["failed"]} for k, v in status.items()},
        "races": out_races,
        "specials": specials,
    }, status


def group_specials(found: list[dict], today: date, now_iso: str) -> list[dict]:
    """One card per seat; one contest per kind of question (winner, each primary), Kalshi and
    Polymarket merged into it."""
    seats = {}
    for f in found:
        seats.setdefault(f["seat"], []).append(f)
    out = []
    for seat, items in seats.items():
        groups = {}
        for f in items:
            label = contest_label(f["title"])
            groups.setdefault((label, f["kind"]), {})[f["venue"]] = f
        contests = []
        for (label, kind), by in groups.items():
            k, p = by.get("kalshi"), by.get("polymarket")
            when = (p or {}).get("date")
            c = {
                "id": re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-"),
                "label": label, "date": when, "until": when, "kind": kind,
                "outcomes": merge_outcomes(k and k["outcomes"], p and p["outcomes"]),
                "links": {**({"kalshi": kalshi_url(k["ref"])} if k else {}),
                          **({"polymarket": polymarket_url(p["ref"])} if p else {})},
                "as_of": {**({"kalshi": now_iso} if k else {}), **({"polymarket": now_iso} if p else {})},
                "stale": {},
                "volume": {**({"kalshi": round(k["volume"], 2)} if k else {}),
                           **({"polymarket": round(p["volume"], 2)} if p else {})},
                "polls": [],
                "has_polls": False,
                "market_titles": [x["title"][:160] for x in (k, p) if x],
            }
            if _live(c, today):
                contests.append(c)
        if not contests:
            continue
        contests.sort(key=lambda c: (c.get("date") or "9999", c["label"]))
        dates = [c["date"] for c in contests if c.get("date")]
        out.append({"id": seat.lower(), "title": seat_title(seat), "place": STATE_NAMES.get(seat.split("-")[2], ""),
                    "about": "", "wiki_url": "", "next_date": min(dates) if dates else None,
                    "contests": contests, "auto": True})
    out.sort(key=lambda r: (r.get("next_date") or "9999", r["title"]))
    return out


def dumps(doc: dict) -> str:
    return json.dumps(doc, indent=1, ensure_ascii=False, allow_nan=False) + "\n"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dry = "--dry-run" in argv
    prev = None
    try:
        with open(OUT, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        prev = None

    def kal(t):
        time.sleep(1.1)                                   # Kalshi answers bursts with 429s
        return kalshi_event(t)

    def wiki(t):
        time.sleep(1.5)
        return wiki_html(t)

    fetch = {"kalshi": kal, "polymarket": polymarket_event, "wiki": wiki,
             "discover_kalshi": discover_kalshi, "discover_polymarket": discover_polymarket}
    now = datetime.now(timezone.utc)
    doc, status = build(now.date(), now, fetch, prev)
    for k, v in status.items():
        print(f"  {k}: {v['ok']} read, {v['failed']} failed")
    if status["kalshi"]["ok"] == 0 and status["polymarket"]["ok"] == 0:
        print("ERROR: neither Kalshi nor Polymarket answered; keeping the last file.")
        return 1
    text = dumps(doc)
    if dry:
        print(text)
        return 0
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    n = sum(len(r["contests"]) for r in doc["races"])
    print(f"wrote {os.path.relpath(OUT, ROOT)}: {len(doc['races'])} races, {n} contests, "
          f"{len(doc['specials'])} specials found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
