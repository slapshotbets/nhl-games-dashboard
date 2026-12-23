"""Build site/index.html from data/games.csv. Use --update to pull new results from the NHL API first."""
import csv, json, sys, time, datetime, urllib.request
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

def main():
    path = ROOT / "data" / "games.csv"
    with path.open(newline="") as f:
        games = {r["id"]: r for r in csv.DictReader(f)}
    if "--update" in sys.argv:
        update(games)
        with path.open("w", newline="") as f:
            w = csv.DictWriter(f, FIELDS, lineterminator="\n"); w.writeheader()
            w.writerows(sorted(games.values(), key=lambda r: (r["date"], r["id"])))
    rows = sorted(games.values(), key=lambda r: (r["date"], r["id"]))
    names = sorted({CODE.get(c, c) for r in rows for c in (r["a"], r["b"])})
    ix = {n: i for i, n in enumerate(names)}
    data = {"teams": names, "logos": old_logos(), "updated": rows[-1]["date"], "games": [
        [int(r["season"]), int(r["type"]), r["date"], ix[CODE.get(r["a"], r["a"])], ix[CODE.get(r["b"], r["b"])],
         int(r["ga"]), int(r["gb"]), r["len"]] for r in rows]}
    html = (ROOT / "site" / "template.html").read_text(encoding="utf-8")
    (ROOT / "site" / "index.html").write_text(
        html.replace("__DATA__", json.dumps(data, separators=(",", ":"))), encoding="utf-8")
    print(f"{len(rows)} games through {rows[-1]['date']}")

if __name__ == "__main__":
    main()
