from pathlib import Path
import csv
import sqlite3

BASE = Path(__file__).resolve().parent


def summarize():
    """Validate the exported totals before reporting per-match event counts."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute("CREATE TABLE events(kind TEXT PRIMARY KEY, n INTEGER NOT NULL CHECK(n>=0))")
        with (BASE / "events.csv").open(encoding="utf-8") as stream:
            rows = csv.DictReader(stream)
            db.executemany("INSERT INTO events VALUES (?,?)", [(r["event"], int(r["count"])) for r in rows])
        totals = dict(db.execute("SELECT kind, n FROM events"))
        if sum(totals.values()) != 1623 or totals.get("GOAL") != 308:
            raise ValueError("Event totals differ from the validated snapshot")
        return db.execute("""
            SELECT kind, n, ROUND(n / 104.0, 2),
                   ROUND(100.0 * n / SUM(n) OVER (), 2)
              FROM events ORDER BY n DESC
        """).fetchall()
    finally:
        db.close()


def reconcile(report):
    """Match ordinary goals to each team's score, excluding shootouts."""
    teams = report["team_codes"]
    if len(set(teams)) != 2 or len(teams) != 2:
        raise ValueError("Two distinct teams are required")
    scores = dict.fromkeys(teams, 0)
    for event in report["events"]:
        if event["event_type"] == "GOAL":
            scores[event["team_code"]] += 1
    expected = [report["match"][k] for k in ("home_score", "away_score")]
    if list(scores.values()) != expected:
        raise ValueError(f"Mismatch: {scores}, expected {expected}")
    return scores


if __name__ == "__main__":
    import sys
    print("event | count | per match | share (%)")
    for row in summarize():
        print(" | ".join(map(str, row)))
    if len(sys.argv) > 1:
        from fifa_match_report import parse_match_report_pdf
        for filename in sys.argv[1:]:
            report = parse_match_report_pdf(Path(filename), "")
            print(report["match"]["match_number"], reconcile(report))
