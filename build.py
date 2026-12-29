"""Build site/index.html from data/games.csv. Use --update to pull new results from the NHL API first."""
import csv, gzip, io, json, sys, time, datetime, urllib.error, urllib.request, base64
from pathlib import Path

ROOT = Path(__file__).parent
FIELDS = "id,season,date,type,a,b,ga,gb,len".split(",")

# Current franchise name -> team codes it has used (relocations and renames combined)
FRANCHISES = {
 "Anaheim Ducks":"ANA", "Arizona Coyotes (inactive)":"WIN PHX ARI", "Boston Bruins":"BOS", "Brooklyn Americans (defunct)":"NYA BRK",
 "Buffalo Sabres":"BUF", "Calgary Flames":"AFM CGY", "Carolina Hurricanes":"HFD CAR", "Chicago Blackhawks":"CHI",
 "Cleveland Barons (defunct)":"OAK CGS CLE", "Colorado Avalanche":"QUE COL", "Columbus Blue Jackets":"CBJ", "Dallas Stars":"MNS DAL",
 "Detroit Red Wings":"DCG DFL DET", "Edmonton Oilers":"EDM", "Florida Panthers":"FLA", "Hamilton Tigers (defunct)":"QBD HAM",
 "Los Angeles Kings":"LAK", "Minnesota Wild":"MIN", "Montréal Canadiens":"MTL", "Montreal Maroons (defunct)":"MMR",
 "Montreal Wanderers (defunct)":"MWN", "Nashville Predators":"NSH", "New Jersey Devils":"KCS CLR NJD", "New York Islanders":"NYI",
 "New York Rangers":"NYR", "Ottawa Senators":"OTT", "Ottawa Senators / St. Louis Eagles (original)":"SEN SLE",
 "Philadelphia Flyers":"PHI", "Pittsburgh Penguins":"PIT", "Pittsburgh Pirates / Philadelphia Quakers (defunct)":"PIR QUA",
 "San Jose Sharks":"SJS", "Seattle Kraken":"SEA", "St. Louis Blues":"STL", "Tampa Bay Lightning":"TBL",
 "Toronto Maple Leafs":"TAN TSP TOR", "Utah Mammoth":"UTA", "Vancouver Canucks":"VAN", "Vegas Golden Knights":"VGK",
 "Washington Capitals":"WSH", "Winnipeg Jets":"ATL WPG",
 # Non-NHL clubs that met NHL teams in early Stanley Cup Finals
 "Calgary Tigers (non-NHL)":"CAT", "Edmonton Eskimos (non-NHL)":"EDE", "Seattle Metropolitans (non-NHL)":"SMT",
 "Vancouver Millionaires / Maroons (non-NHL)":"VMI VMA", "Victoria Cougars (non-NHL)":"VIC",
}
CODE = {c: name for name, codes in FRANCHISES.items() for c in codes.split()}

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nhl-dashboard"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def old_logos():
    """Newest logo for each franchise that the NHL has a season-specific file for.
    A failure here only costs the old logos; the rest of the dashboard still builds."""
    try:
        teams = get("https://api.nhle.com/stats/rest/en/team?include=logos")["data"]
        by_code = {}
        for t in teams:
            light = [l for l in t.get("logos") or [] if l.get("background") == "light"]
            if light:
                by_code[t["triCode"]] = max(light, key=lambda l: l["endSeason"])["secureUrl"]
        found = {}
        for name, codes in FRANCHISES.items():
            # Latest code first, e.g. SLE before SEN
            for code in reversed(codes.split()):
                if code in by_code:
                    found[name] = by_code[code]
                    break
        print(f"Found logos for {len(found)} of {len(FRANCHISES)} franchises")
        return found
    except Exception as e:
        print(f"::warning::Couldn't load the NHL logo list: {e}")
        return {}

def parse(g):
    """Turn one API game into a row, or None if it isn't a finished regular season / playoff game."""
    if g.get("gameType") not in (2, 3) or g.get("gameState") not in ("OFF", "FINAL"):
        return None
    h, a = g["homeTeam"], g["awayTeam"]
    last = g.get("gameOutcome", {}).get("lastPeriodType", "REG")
    return {"id": str(g["id"]), "season": str(g["season"])[:4], "date": g["gameDate"], "type": str(g["gameType"]),
            "a": h["abbrev"], "b": a["abbrev"], "ga": str(h["score"]), "gb": str(a["score"]),
            "len": {"REG": "R", "OT": "O", "SO": "S"}[last]}

def update(games):
    today = datetime.date.today()
    start = today.year if today.month >= 9 else today.year - 1
    # Refresh the current and previous season so a missed run can't leave a gap
    for year in (start - 1, start):
        teams = {c for r in games.values() if int(r["season"]) >= start - 1 for c in (r["a"], r["b"])}
        for team in sorted(teams):
            try:
                data = get(f"https://api-web.nhle.com/v1/club-schedule-season/{team}/{year}{year+1}")
            except urllib.error.HTTPError as e:
                if e.code == 404: continue
                raise
            for g in data.get("games", []):
                row = parse(g)
                if row: games[row["id"]] = row
            time.sleep(0.5)

GOAL_FIELDS = "game,event,period,ptype,time,team,sid,scorer,a1id,a1,a2id,a2,gid,goalie,shot,x,y,sit".split(",")
GOALS_FROM = 2026   # goals-base.csv.gz holds every season before this one
PENALTIES = "https://raw.githubusercontent.com/slapshotbets/nhl-penalty-dashboard/main/"
SHOTS = ["wrist", "snap", "slap", "tip-in", "backhand", "deflected", "wrap-around", "poke", "bat", "between-legs", "cradle"]

def current_season():
    today = datetime.date.today()
    return today.year if today.month >= 9 else today.year - 1

def find(name):
    """Data files live in data/, but accept them at the top level too (where uploads land)."""
    return next((p for p in (ROOT / "data" / name, ROOT / name) if p.exists()), None)

def read_csv(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def read_goals():
    goals = {}
    names = ["goals-base.csv.gz"] + [f"goals-{y}.csv" for y in range(GOALS_FROM, current_season() + 1)]
    for name in names:
        path = find(name)
        if path:
            for r in read_csv(path):
                goals.setdefault(r["game"], []).append(r)
    return goals

def parse_goals(game_id, data, codes):
    text = lambda v: v.get("default", "") if isinstance(v, dict) else (v or "")
    names = {p["playerId"]: f'{text(p.get("firstName"))} {text(p.get("lastName"))}'.strip() for p in data.get("rosterSpots", [])}
    out = []
    for play in data.get("plays", []):
        if play.get("typeDescKey") != "goal":
            continue
        d, pd = play.get("details", {}), play.get("periodDescriptor", {})
        ids = [d.get(k, "") for k in ("scoringPlayerId", "assist1PlayerId", "assist2PlayerId", "goalieInNetId")]
        out.append({"game": game_id, "event": play.get("eventId", ""), "period": pd.get("number", 0),
            "ptype": pd.get("periodType", "REG"), "time": play.get("timeInPeriod", ""),
            "team": codes[0] if d.get("eventOwnerTeamId") == data["homeTeam"]["id"] else codes[1],
            "sid": ids[0], "scorer": names.get(ids[0], ""), "a1id": ids[1], "a1": names.get(ids[1], ""),
            "a2id": ids[2], "a2": names.get(ids[2], ""), "gid": ids[3], "goalie": names.get(ids[3], ""),
            "shot": d.get("shotType", ""), "x": d.get("xCoord", ""), "y": d.get("yCoord", ""),
            "sit": play.get("situationCode", "")})
    return out

def update_goals(games):
    """Fetch goals for any recent game that is missing some, plus the last few days in case of corrections."""
    goals = read_goals()
    recent = str(datetime.date.today() - datetime.timedelta(days=3))
    changed = {}
    for r in sorted(games.values(), key=lambda r: (r["date"], r["id"])):
        season = int(r["season"])
        if season < GOALS_FROM:
            continue
        expected = int(r["ga"]) + int(r["gb"]) - (r["len"] == "S")
        have = sum(g["ptype"] != "SO" for g in goals.get(r["id"], []))
        if have == expected and r["date"] < recent:
            continue
        try:
            rows = parse_goals(r["id"], get(f"https://api-web.nhle.com/v1/gamecenter/{r['id']}/play-by-play"), (r["a"], r["b"]))
        except urllib.error.HTTPError as e:
            print(f"::warning::No play-by-play for game {r['id']} (HTTP {e.code})")
            continue
        if rows:
            goals[r["id"]] = rows
            changed[season] = changed.get(season, 0) + 1
        time.sleep(0.2)
    for season, n in changed.items():
        path = ROOT / "data" / f"goals-{season}.csv"
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, GOAL_FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(g for k in sorted(goals) if int(k) // 1000000 == season for g in goals[k])
        print(f"{season}: fetched goals for {n} games")

def read_penalties():
    """Penalties come from the penalty dashboard's own files. If they can't be read, carry on without them."""
    pens = {}
    for name in ["penalties-base.csv.gz"] + [f"penalties-{y}.csv" for y in range(GOALS_FROM, current_season() + 1)]:
        try:
            local = ROOT / "penalty-data" / name   # only used for testing
            if local.exists():
                raw = local.read_bytes()
            else:
                with urllib.request.urlopen(urllib.request.Request(PENALTIES + name, headers={"User-Agent": "nhl-dashboard"}), timeout=120) as r:
                    raw = r.read()
            if name.endswith(".gz"):
                raw = gzip.decompress(raw)
            for r in csv.DictReader(io.StringIO(raw.decode("utf-8"))):
                pens.setdefault(r["id"], []).append(r)
        except Exception as e:
            print(f"::warning::Couldn't read {name} from the penalty dashboard: {e}")
    return pens

def clock(time_text):
    try:
        m, s = time_text.split(":")[:2]
        return int(m) * 60 + int(s)
    except ValueError:   # a few old records have no usable time
        return 0

def describe_goal(g, home_code, season):
    """Returns (home side?, strength, empty net?). Strength is only recorded from 2009-10."""
    home = g["team"] == home_code
    strength, empty = "", False   # both need the situation code
    if g["sit"]:
        away_g, away_s, home_s, home_g = (int(c) for c in str(int(float(g["sit"]))).zfill(4))
        empty = (away_g if home else home_g) == 0
        if away_s + home_s <= 1:
            strength, empty = "PS", False
        else:
            diff = (home_s - (1 - home_g)) - (away_s - (1 - away_g))   # don't count an extra attacker as a power play
            diff = diff if home else -diff
            strength = "PP" if diff > 0 else "SH" if diff < 0 else "EV"
            empty = (away_g if home else home_g) == 0
    return home, strength, empty

def write_goal_files(rows, goals, pens, ix):
    """One file per season of game details (loaded when a game is opened) and one of team scoring totals."""
    details, totals = {}, {}
    for r in rows:
        season, gid = int(r["season"]), r["id"]
        names, name_ix = details.setdefault(season, ({}, {"": 0}))
        nm = lambda n: name_ix.setdefault(n, len(name_ix))
        gl, pl = [], []
        teams = (ix[CODE.get(r["a"], r["a"])], ix[CODE.get(r["b"], r["b"])])
        for g in sorted(goals.get(gid, []), key=lambda g: (int(g["period"]), clock(g["time"]))):
            home, strength, empty = describe_goal(g, r["a"], season)
            so = g["ptype"] == "SO"
            gl.append([int(g["period"]), g["time"], int(home), nm(g["scorer"]), nm(g["a1"]), nm(g["a2"]), nm(g["goalie"]),
                       g["shot"], strength, int(empty and not so), int(so)])
            if so:
                continue
            period, sec = int(g["period"]), clock(g["time"])
            minute = (period - 1) * 20 + min(sec // 60, 19) if period <= 3 else 60
            shot = SHOTS.index(g["shot"]) if g["shot"] in SHOTS else len(SHOTS)
            for side in (0, 1):   # 0 = home team's totals, 1 = away team's
                against = int(home != (side == 0))
                t = totals.setdefault(teams[side], {}).setdefault(f"{season}|{r['type']}", [None] * 4)
                slot = side * 2 + against
                if t[slot] is None:
                    t[slot] = [0] * (61 + len(SHOTS) + 1 + 5)
                v = t[slot]
                v[minute] += 1
                v[61 + shot] += 1
                base = 61 + len(SHOTS) + 1
                if strength:
                    v[base + ["EV", "PP", "SH", "PS"].index(strength)] += 1
                v[base + 4] += empty
        for p in pens.get(gid, []):
            pl.append([int(float(p["period"] or 0)), p["time"] if p["time"][-2:].isdigit() and ":" in p["time"] else "0:00", int(p["side"] == "H"), nm(p["player"]), p["type"], int(float(p["min"] or 0))])
        pl.sort(key=lambda p: (p[0], clock(p[1])))
        if gl or pl:
            names[gid] = {"g": gl, "p": pl}
    out = ROOT / "site" / "games"
    out.mkdir(parents=True, exist_ok=True)
    blobs = {}
    for season, (games, name_ix) in details.items():
        blobs[f"games/{season}.json"] = json.dumps({"names": list(name_ix), "games": games}, separators=(",", ":"))
    blobs["scoring.json"] = json.dumps({"shots": SHOTS, "teams": totals}, separators=(",", ":"))
    for name, text in blobs.items():
        (ROOT / "site" / name).write_text(text, encoding="utf-8")
    return blobs

def main():
    path = ROOT / "data" / "games.csv"
    with path.open(newline="") as f:
        games = {r["id"]: r for r in csv.DictReader(f)}
    if "--update" in sys.argv:
        update(games)
        with path.open("w", newline="") as f:
            w = csv.DictWriter(f, FIELDS, lineterminator="\n"); w.writeheader()
            w.writerows(sorted(games.values(), key=lambda r: (r["date"], r["id"])))
        update_goals(games)
    rows = sorted(games.values(), key=lambda r: (r["date"], r["id"]))
    names = sorted({CODE.get(c, c) for r in rows for c in (r["a"], r["b"])})
    ix = {n: i for i, n in enumerate(names)}
    data = {"teams": names, "logos": old_logos(), "updated": rows[-1]["date"], "games": [
        [int(r["season"]), int(r["type"]), r["date"], ix[CODE.get(r["a"], r["a"])], ix[CODE.get(r["b"], r["b"])],
         int(r["ga"]), int(r["gb"]), r["len"], r["id"]] for r in rows]}
    blobs = write_goal_files(rows, read_goals(), read_penalties(), ix)
    html = (ROOT / "site" / "template.html").read_text(encoding="utf-8")
    (ROOT / "site" / "index.html").write_text(
        html.replace("__DATA__", json.dumps(data, separators=(",", ":"))), encoding="utf-8")
    if "--preview" in sys.argv:   # a single file that works without a web server, with the last two seasons of details
        last = max(int(r["season"]) for r in rows)
        keep = {k: v for k, v in blobs.items() if k in ("scoring.json", f"games/{last}.json", f"games/{last-1}.json")}
        inline = "<script>window.INLINE=" + json.dumps(keep).replace("</", "<\\/") + "</script>"
        page = (ROOT / "site" / "index.html").read_text(encoding="utf-8").replace("<script>\nconst D=", inline + "\n<script>\nconst D=")
        (ROOT / "preview.html").write_text(page, encoding="utf-8")
    print(f"{len(rows)} games through {rows[-1]['date']}")

if __name__ == "__main__":
    main()
