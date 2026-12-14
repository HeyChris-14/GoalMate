from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from pypdf import PdfReader

import hashlib
import re
import unicodedata


def stable_hash(*parts):
    return hashlib.sha256(repr(parts).encode("utf-8")).hexdigest()


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_path(path):
    return path.name


def canonical_match_stage(value):
    return clean_pdf_value(value).upper()


def repair_verified_pdf_ligatures(value):
    pairs = [(token, unicodedata.normalize("NFKC", token))
             for token in value.split() if re.search(r"[\ufb00-\ufb06]", token)]
    return unicodedata.normalize("NFKC", value), pairs


def clean_pdf_value(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


META_MATCH_RE = re.compile(
    r"^(?P<home>.+?)\s+v\.\s+(?P<away>.+?)\s+"
    r"(?P<home_score>\d+)-(?P<away_score>\d+)(?P<detail>.*)$"
)
META_DETAIL_RE = re.compile(
    r"#(?P<number>\d+)\s*\|\s*(?P<date>\d{1,2}\s+\w+\s+\d{4})\s*\|\s*(?P<location>.+)$"
)
TEAM_HEADING_RE = re.compile(r"^(?P<name>.+?)\s+\((?P<code>[A-Z]{3})\)")
LINEUP_ROW_RE = re.compile(
    r"(?:^|[^\d])(?P<number>\d{1,2})\s*(?P<position>GK|DF|MF|FW)\s*"
    r"(?P<name>.+?)(?:\s{2,}.*)?$"
)
PLAYER_STAT_RE = re.compile(
    r"^\s*(?P<number>\d{1,2})\s+(?P<position>GK|DF|MF|FW)\s+"
    r"(?P<name>.+?)\s{2,}(?P<numbers>.+?)\s*$"
)
TIME_RE = re.compile(r"(?<!\d)(?P<minute>HT|PET|\d{1,3}(?:\+\d+)?')")
PLAYER_REF_RE = re.compile(r"(?P<name>[^:\[\]]+?)\s*\[(?P<number>\d{1,2})\]")
SUB_RE = re.compile(
    r"ON:\s*(?P<on_name>.+?)\s*\[(?P<on_number>\d{1,2})\]\s*/\s*"
    r"OFF:\s*(?P<off_name>.+?)\s*\[(?P<off_number>\d{1,2})\]"
)
CAPTAIN_CHANGE_RE = re.compile(
    r"(?:C\s*)?NEW:\s*.+?\[\d{1,2}\]\s*/\s*OLD:\s*.+?\[\d{1,2}\]"
)


def _parse_metadata(page_text: str) -> dict[str, Any]:
    lines = [clean_pdf_value(line) for line in page_text.splitlines() if line.strip()]
    match_line = next((line for line in lines if " v. " in line and re.search(r"\d+-\d+", line)), None)
    detail_line = next((line for line in lines if line.startswith("#") and "|" in line), None)
    if match_line is None or detail_line is None:
        raise ValueError("Match report metadata was not found")
    match = META_MATCH_RE.match(match_line)
    detail = META_DETAIL_RE.search(detail_line)
    if match is None or detail is None:
        raise ValueError("Match report metadata format was not recognized")
    location = clean_pdf_value(detail.group("location"))
    location, separator, attendance_text = location.partition(" / Attendance:")
    location_parts = [clean_pdf_value(part) for part in location.split(" / ")]
    if len(location_parts) != 3:
        raise ValueError("Match report location format was not recognized")
    city, venue, country_code = location_parts
    stage_index = lines.index(match_line) - 1
    stage = canonical_match_stage(lines[stage_index]) if stage_index >= 0 else "UNKNOWN"
    score_detail = clean_pdf_value(match.group("detail")) or None
    pso = re.search(r"(\d+)-(\d+)\s+PSO", score_detail or "")
    return {
        "match_number": int(detail.group("number")),
        "stage": stage,
        "home_team": match.group("home"),
        "away_team": match.group("away"),
        "home_score": int(match.group("home_score")),
        "away_score": int(match.group("away_score")),
        "score_detail": score_detail,
        "home_penalty_score": int(pso.group(1)) if pso else None,
        "away_penalty_score": int(pso.group(2)) if pso else None,
        "match_date": datetime.strptime(detail.group("date"), "%d %B %Y").date().isoformat(),
        "city": city,
        "venue": venue,
        "country_code": country_code,
        "attendance": (
            int(re.sub(r"\D", "", attendance_text))
            if separator and re.search(r"\d", attendance_text)
            else None
        ),
    }


def _parse_lineup_half(value: str) -> dict[str, Any] | None:
    match = LINEUP_ROW_RE.search(value)
    if match is None:
        return None
    name = re.sub(r"\s+\(C\)$", "", match.group("name").strip())
    return {
        "shirt_number": int(match.group("number")),
        "position": match.group("position"),
        "player_name": clean_pdf_value(name),
    }


def _parse_lineups(page_text: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    lines = page_text.splitlines()
    table_header = next(line for line in lines if line.count("#") >= 2 and "POS" in line)
    table_header_index = lines.index(table_header)
    heading_line = next(
        line
        for line in reversed(lines[:table_header_index])
        if len(re.findall(r"\([A-Z]{3}\)", line)) == 2 and ":" not in line
    )
    heading_matches = list(re.finditer(r"([^\s].*?)\s+\(([A-Z]{3})\)", heading_line))
    if len(heading_matches) != 2:
        raise ValueError("Could not identify both lineup team headings")
    codes = [heading_matches[0].group(2), heading_matches[1].group(2)]
    names = [clean_pdf_value(heading_matches[0].group(1)), clean_pdf_value(heading_matches[1].group(1))]
    divider = table_header.find("#", 1)
    if divider < 1:
        raise ValueError("Could not locate lineup column divider")

    lineups: list[dict[str, Any]] = []
    role = "STARTER"
    in_table = False
    active_team_columns = [True, True]
    for line in lines:
        if line == table_header:
            in_table = True
            continue
        if not in_table:
            continue
        if line.strip().startswith("SUBSTITUTES"):
            role = "SUBSTITUTE"
            continue
        halves = [line[:divider], line[divider:]]
        for index, half in enumerate(halves):
            if half.strip().startswith("HEAD COACH"):
                active_team_columns[index] = False
                continue
            if not active_team_columns[index]:
                continue
            player = _parse_lineup_half(half)
            if player:
                player.update(
                    {
                        "team_code": codes[index],
                        "team_name": names[index],
                        "lineup_role": role,
                    }
                )
                lineups.append(player)
        if not any(active_team_columns):
            break
    starter_counts = {
        code: sum(
            player["team_code"] == code and player["lineup_role"] == "STARTER"
            for player in lineups
        )
        for code in codes
    }
    if any(count != 11 for count in starter_counts.values()) or len(lineups) < 40:
        raise ValueError(
            f"Expected 11 starters per team and at least 40 listed players, parsed {len(lineups)}"
        )
    return lineups, {codes[0]: names[0], codes[1]: names[1]}


def _parse_player_statistics(page_text: str, team_names: dict[str, str]) -> list[dict[str, Any]]:
    stats: list[dict[str, Any]] = []
    current_team: str | None = None
    role = "STARTER"
    for line in page_text.splitlines():
        stripped = clean_pdf_value(line)
        for code, name in team_names.items():
            if stripped.casefold().startswith(f"{name} ({code})".casefold()):
                current_team = code
                role = "STARTER"
                break
        if stripped == "SUBSTITUTES":
            role = "SUBSTITUTE"
            continue
        match = PLAYER_STAT_RE.match(line)
        if match is None or current_team is None:
            continue
        values = [int(value) for value in re.findall(r"\d+", match.group("numbers"))]
        if len(values) == 11:
            values.insert(0, None)
        if len(values) != 12:
            raise ValueError(f"Unexpected player-stat column count ({len(values)}): {line}")
        (
            minutes,
            goals,
            goals_conceded,
            assists,
            attempts,
            attempts_on_target,
            penalties,
            fouls_against,
            fouls_for,
            yellow_cards,
            second_yellow_red,
            direct_red,
        ) = values
        stats.append(
            {
                "team_code": current_team,
                "shirt_number": int(match.group("number")),
                "position": match.group("position"),
                "player_name": clean_pdf_value(match.group("name")),
                "lineup_role": role,
                "minutes_played": minutes,
                "goals": goals,
                "goals_conceded": goals_conceded,
                "assists": assists,
                "attempts": attempts,
                "attempts_on_target": attempts_on_target,
                "penalties": penalties,
                "fouls_against": fouls_against,
                "fouls_for": fouls_for,
                "yellow_cards": yellow_cards,
                "second_yellow_red": second_yellow_red,
                "direct_red": direct_red,
            }
        )
    if not stats:
        raise ValueError("No player statistics were parsed")
    return stats


def _parse_team_statistics(page_text: str, team_names: dict[str, str]) -> dict[str, dict[str, Any]]:
    labels = {
        "Attempts at Goal (Total/On Target)": "attempts_total_on_target",
        "Attempts at Goal blocked": "attempts_blocked",
        "Fouls Against": "fouls_against",
        "Corners": "corners",
        "Direct free kicks": "direct_free_kicks",
        "Indirect free kicks": "indirect_free_kicks",
        "Penalties (total/scored)": "penalties_total_scored",
        "Offsides": "offsides",
        "Own goals": "own_goals",
        "Yellow cards": "yellow_cards",
        "Red Cards for second caution": "second_yellow_red",
        "Direct red cards": "direct_red",
        "Ball possession": "possession_percent",
    }
    codes = list(team_names)
    output = {codes[0]: {}, codes[1]: {}}
    for line in page_text.splitlines():
        for label, key in labels.items():
            if label not in line:
                continue
            left, right = line.split(label, 1)
            left_value = clean_pdf_value(left)
            right_value = clean_pdf_value(right)
            output[codes[0]][key] = left_value
            output[codes[1]][key] = right_value
            break
    if any(len(values) != len(labels) for values in output.values()):
        raise ValueError("Team statistics were incomplete")
    return output


def _minute_from(value: str) -> str | None:
    matches = list(TIME_RE.finditer(value))
    return matches[-1].group("minute").rstrip("'") if matches else None


def _minute_sort_value(minute: str | None) -> int:
    if minute == "HT":
        return 45
    if minute == "PET":
        return 90
    if minute is None:
        return 10_000
    base, _, extra = minute.partition("+")
    return int(base) + (int(extra) if extra else 0)


def _parse_events(
    page_texts: list[str],
    player_stats: list[dict[str, Any]],
    team_names: dict[str, str],
    team_stats: dict[str, dict[str, Any]],
    match_scores: dict[str, int],
    match_number: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    stat_lookup = {
        (stat["team_code"], stat["shirt_number"]): stat for stat in player_stats
    }
    events: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    shootout_pairs: list[dict[str, Any]] = []
    codes = list(team_names)

    for page_text in page_texts:
        lines = page_text.splitlines()
        heading = next((line for line in lines if "Match events" in line), None)
        if heading is None:
            continue
        divider = heading.index("Match events")
        last_minute = {codes[0]: None, codes[1]: None}
        last_marker: dict[str, dict[str, Any] | None] = {codes[0]: None, codes[1]: None}

        for line in lines:
            shootout = re.search(
                r"(?P<home>[^\[]+)\[(?P<home_number>\d+)\]\s+"
                r"(?P<home_score>\d+)\s*-\s*(?P<away_score>\d+)\s+"
                r"(?P<away>[^\[]+)\[(?P<away_number>\d+)\]",
                line,
            )
            if shootout:
                shootout_pairs.append(
                    {
                        "home_player": clean_pdf_value(shootout.group("home")),
                        "home_shirt_number": int(shootout.group("home_number")),
                        "away_player": clean_pdf_value(shootout.group("away")),
                        "away_shirt_number": int(shootout.group("away_number")),
                        "home_cumulative_score": int(shootout.group("home_score")),
                        "away_cumulative_score": int(shootout.group("away_score")),
                    }
                )
                continue

            positioned_line, _ = repair_verified_pdf_ligatures(line)
            positioned_line = positioned_line.replace("\u00a0", " ")
            stripped_line = positioned_line.strip()
            if not stripped_line or stripped_line.startswith(("VAR ", "AVAR ", "Additional time")):
                continue
            line_minute = _minute_from(positioned_line)
            substitutions = list(SUB_RE.finditer(positioned_line))
            if substitutions:
                for substitution in substitutions:
                    team_code = codes[0] if substitution.start() < divider else codes[1]
                    event_minute = line_minute or last_minute[team_code]
                    if event_minute:
                        last_minute[team_code] = event_minute
                    events.append(
                        {
                            "team_code": team_code,
                            "event_type": "SUBSTITUTION",
                            "minute": event_minute,
                            "player_name": clean_pdf_value(substitution.group("on_name")),
                            "player_shirt_number": int(substitution.group("on_number")),
                            "related_player_name": clean_pdf_value(substitution.group("off_name")),
                            "related_player_shirt_number": int(substitution.group("off_number")),
                            "assist_player_name": None,
                            "assist_player_shirt_number": None,
                        }
                    )
                    last_marker[team_code] = None
                positioned_line = SUB_RE.sub(
                    lambda match: " " * len(match.group(0)), positioned_line
                )
                if not PLAYER_REF_RE.search(positioned_line):
                    continue
            positioned_line = CAPTAIN_CHANGE_RE.sub(
                lambda match: " " * len(match.group(0)), positioned_line
            )
            if not PLAYER_REF_RE.search(positioned_line):
                continue
            references_by_team = {codes[0]: [], codes[1]: []}
            for reference in PLAYER_REF_RE.finditer(positioned_line):
                # Both teams can have events on the same physical line.  Assign
                # each player reference by its horizontal position instead of
                # treating the second team's player as an assist for the first.
                raw_name = reference.group("name")
                visible_name_start = reference.start("name") + len(raw_name) - len(raw_name.lstrip())
                team_code = codes[0] if visible_name_start < divider else codes[1]
                references_by_team[team_code].append(
                    {
                        "name": clean_pdf_value(raw_name),
                        "number": int(reference.group("number")),
                    }
                )
            for team_code, player_references in references_by_team.items():
                if not player_references:
                    continue
                if line_minute:
                    last_minute[team_code] = line_minute
                    marker = {
                        "team_code": team_code,
                        "minute": line_minute,
                        "primary": player_references[0],
                        "secondary": (
                            player_references[1] if len(player_references) > 1 else None
                        ),
                    }
                    markers.append(marker)
                    last_marker[team_code] = marker
                    continue
                for player in player_references:
                    if last_marker[team_code] and last_marker[team_code]["secondary"] is None:
                        last_marker[team_code]["secondary"] = player
                        continue
                    if last_minute[team_code]:
                        marker = {
                            "team_code": team_code,
                            "minute": last_minute[team_code],
                            "primary": player,
                            "secondary": None,
                        }
                        markers.append(marker)
                        last_marker[team_code] = marker

    quotas = {
        key: {
            "goals": int(stat["goals"] or 0),
            "assists": int(stat["assists"] or 0),
            "yellow": int(stat["yellow_cards"] or 0),
            "second_yellow_red": int(stat["second_yellow_red"] or 0),
            "direct_red": int(stat["direct_red"] or 0),
        }
        for key, stat in stat_lookup.items()
    }
    for marker in markers:
        marker["used_numbers"] = set()

    def marker_stats(marker: dict[str, Any]) -> list[dict[str, Any]]:
        output = []
        for reference in (marker["primary"], marker.get("secondary")):
            if not reference:
                continue
            stat = stat_lookup.get((marker["team_code"], reference["number"]))
            if stat:
                output.append(stat)
        return output

    def append_marker_event(
        marker: dict[str, Any],
        event_type: str,
        player_stat: dict[str, Any],
        *,
        assist_stat: dict[str, Any] | None = None,
        scoring_team_code: str | None = None,
        player_team_code: str | None = None,
        event_detail: str = "",
        derivation: str,
    ) -> None:
        events.append(
            {
                "team_code": scoring_team_code or marker["team_code"],
                "player_team_code": player_team_code or marker["team_code"],
                "event_type": event_type,
                "event_detail": event_detail,
                "event_derivation": derivation,
                "minute": marker["minute"],
                "player_name": player_stat["player_name"],
                "player_shirt_number": player_stat["shirt_number"],
                "assist_player_name": assist_stat["player_name"] if assist_stat else None,
                "assist_player_shirt_number": assist_stat["shirt_number"] if assist_stat else None,
                "related_player_name": None,
                "related_player_shirt_number": None,
            }
        )
        marker["used_numbers"].add(player_stat["shirt_number"])
        if assist_stat:
            marker["used_numbers"].add(assist_stat["shirt_number"])

    # Paired references may be printed as scorer/assist or assist/scorer.  Player
    # statistics disambiguate the direction without relying on icon-font glyphs.
    for marker in markers:
        stats = marker_stats(marker)
        if len(stats) != 2:
            continue
        for scorer, assistant in (stats, list(reversed(stats))):
            scorer_key = (marker["team_code"], scorer["shirt_number"])
            assistant_key = (marker["team_code"], assistant["shirt_number"])
            if quotas[scorer_key]["goals"] and quotas[assistant_key]["assists"]:
                append_marker_event(
                    marker,
                    "GOAL",
                    scorer,
                    assist_stat=assistant,
                    derivation="EVENT_MARKER_AND_PLAYER_STATS",
                )
                quotas[scorer_key]["goals"] -= 1
                quotas[assistant_key]["assists"] -= 1
                break

    # Allocate remaining unassisted goals in chronological order.  This also
    # prevents a scorer's later penalty-miss marker from becoming a duplicate goal.
    for marker in markers:
        if marker["used_numbers"]:
            continue
        for stat in marker_stats(marker):
            key = (marker["team_code"], stat["shirt_number"])
            if quotas[key]["goals"]:
                append_marker_event(
                    marker,
                    "GOAL",
                    stat,
                    derivation="EVENT_MARKER_AND_GOAL_QUOTA",
                )
                quotas[key]["goals"] -= 1
                break

    # Discipline markers use the same official minute/player references and the
    # report's player-stat totals to distinguish yellow from red icon glyphs.
    for marker in markers:
        for stat in marker_stats(marker):
            key = (marker["team_code"], stat["shirt_number"])
            if stat["shirt_number"] in marker["used_numbers"]:
                continue
            if quotas[key]["yellow"]:
                append_marker_event(
                    marker,
                    "YELLOW_CARD",
                    stat,
                    derivation="EVENT_MARKER_AND_CARD_QUOTA",
                )
                quotas[key]["yellow"] -= 1
                if quotas[key]["second_yellow_red"] and quotas[key]["yellow"] == 0:
                    append_marker_event(
                        marker,
                        "RED_CARD",
                        stat,
                        event_detail="SECOND_YELLOW",
                        derivation="EVENT_MARKER_AND_CARD_QUOTA",
                    )
                    quotas[key]["second_yellow_red"] -= 1
                continue
            if quotas[key]["direct_red"]:
                append_marker_event(
                    marker,
                    "RED_CARD",
                    stat,
                    derivation="EVENT_MARKER_AND_CARD_QUOTA",
                )
                quotas[key]["direct_red"] -= 1

    # A substitute can be booked at the same minute as entering, with the report
    # rendering only one player reference.  Reuse that official substitution
    # minute for any still-unplaced discipline total for the same player.
    for (team_code, shirt_number), remaining in quotas.items():
        stat = stat_lookup[(team_code, shirt_number)]
        while remaining["yellow"]:
            substitution = next(
                (
                    event
                    for event in events
                    if event["event_type"] == "SUBSTITUTION"
                    and event["team_code"] == team_code
                    and event["player_shirt_number"] == shirt_number
                ),
                None,
            )
            if substitution is None:
                break
            synthetic_marker = {
                "team_code": team_code,
                "minute": substitution["minute"],
                "used_numbers": set(),
            }
            append_marker_event(
                synthetic_marker,
                "YELLOW_CARD",
                stat,
                derivation="SUBSTITUTION_MINUTE_AND_CARD_QUOTA",
            )
            remaining["yellow"] -= 1

    # A penalty missed is drawn as an icon in the PDF.  Team statistics provide
    # total/scored, while the player PK column identifies the taker.
    for team_code in codes:
        penalty_value = team_stats[team_code].get("penalties_total_scored", "0 / 0")
        penalty_numbers = [int(value) for value in re.findall(r"\d+", penalty_value)]
        missed_penalties = (
            max(0, penalty_numbers[0] - penalty_numbers[1])
            if len(penalty_numbers) >= 2
            else 0
        )
        for _ in range(missed_penalties):
            candidate = next(
                (
                    (marker, stat)
                    for marker in markers
                    if marker["team_code"] == team_code and not marker["used_numbers"]
                    for stat in marker_stats(marker)
                    if stat.get("penalties")
                ),
                None,
            )
            if candidate:
                marker, stat = candidate
                append_marker_event(
                    marker,
                    "OTHER",
                    stat,
                    event_detail="PENALTY_MISSED",
                    derivation="EVENT_MARKER_AND_TEAM_PENALTY_STATS",
                )

    # Extremely rare icon-extraction gaps can omit the scorer reference while the
    # official player stats and a remaining official minute marker still agree.
    for (team_code, shirt_number), remaining in quotas.items():
        while remaining["goals"]:
            stat = stat_lookup[(team_code, shirt_number)]
            candidate = next(
                (
                    marker
                    for marker in markers
                    if not marker["used_numbers"] and marker["team_code"] == team_code
                ),
                None,
            ) or next((marker for marker in markers if not marker["used_numbers"]), None)
            if candidate is None:
                raise ValueError(
                    f"Could not place official goal for {team_code} #{shirt_number}"
                )
            append_marker_event(
                candidate,
                "GOAL",
                stat,
                scoring_team_code=team_code,
                player_team_code=team_code,
                event_detail="STAT_MINUTE_INFERRED",
                derivation="PLAYER_STATS_AND_REMAINING_EVENT_MARKER",
            )
            remaining["goals"] -= 1

    # Scoreboard goals not credited in player statistics are own goals.  Bind the
    # beneficiary team to the score and the opposing player to the official marker.
    stat_goals_by_team = {
        code: sum(stat["goals"] for stat in player_stats if stat["team_code"] == code)
        for code in codes
    }
    for scoring_team_code in codes:
        own_goal_count = match_scores[scoring_team_code] - stat_goals_by_team[scoring_team_code]
        opponent_code = codes[1] if scoring_team_code == codes[0] else codes[0]
        for _ in range(max(0, own_goal_count)):
            candidate = next(
                (
                    (marker, stat)
                    for marker in markers
                    if marker["team_code"] == opponent_code and not marker["used_numbers"]
                    for stat in marker_stats(marker)
                ),
                None,
            )
            if candidate is None:
                raise ValueError(f"Could not place own goal benefiting {scoring_team_code}")
            marker, stat = candidate
            append_marker_event(
                marker,
                "GOAL",
                stat,
                scoring_team_code=scoring_team_code,
                player_team_code=opponent_code,
                event_detail="OWN_GOAL",
                derivation="SCOREBOARD_DELTA_AND_OPPONENT_EVENT_MARKER",
            )

    # Some PDF layouts put the assist reference on a neighbouring minute line.
    # Attach every remaining official assist total to the nearest unassisted goal
    # for the same team; both the player identity and minute remain report-backed.
    for (team_code, shirt_number), remaining in quotas.items():
        stat = stat_lookup[(team_code, shirt_number)]
        while remaining["assists"]:
            assist_minutes = [
                _minute_sort_value(marker["minute"])
                for marker in markers
                if marker["team_code"] == team_code
                and any(
                    item["shirt_number"] == shirt_number for item in marker_stats(marker)
                )
            ]
            reference_minute = assist_minutes[0] if assist_minutes else None
            candidates = [
                event
                for event in events
                if event["event_type"] == "GOAL"
                and event["team_code"] == team_code
                and not event.get("assist_player_shirt_number")
                and event.get("event_detail") != "OWN_GOAL"
                and event["player_shirt_number"] != shirt_number
            ]
            if not candidates:
                raise ValueError(
                    f"Could not place official assist for {team_code} #{shirt_number}"
                )
            candidates.sort(
                key=lambda event: (
                    abs(_minute_sort_value(event["minute"]) - reference_minute)
                    if reference_minute is not None
                    else _minute_sort_value(event["minute"]),
                    _minute_sort_value(event["minute"]),
                )
            )
            goal = candidates[0]
            goal["assist_player_name"] = stat["player_name"]
            goal["assist_player_shirt_number"] = stat["shirt_number"]
            goal["event_derivation"] = "EVENT_MARKERS_AND_ASSIST_QUOTA"
            remaining["assists"] -= 1

    events.sort(key=lambda event: _minute_sort_value(event["minute"]))
    for sequence, event in enumerate(events, start=1):
        event["sequence"] = sequence
        event["source_event_key"] = stable_hash(
            match_number,
            event["event_type"],
            event["minute"],
            event["team_code"],
            event["player_shirt_number"],
            sequence,
        )
    return events, shootout_pairs


def parse_match_report_pages(
    page_texts: list[str], source: dict[str, Any] | None = None
) -> dict[str, Any]:
    if len(page_texts) < 4:
        raise ValueError("A full-time match report must contain at least four pages")
    metadata = _parse_metadata(page_texts[0])
    lineups, team_names = _parse_lineups(page_texts[0])
    player_stats = _parse_player_statistics(page_texts[-1], team_names)
    team_stats_page = page_texts[-2]
    team_stats = _parse_team_statistics(team_stats_page, team_names)
    event_pages = page_texts[1:-2]
    events, shootout_pairs = _parse_events(
        event_pages,
        player_stats,
        team_names,
        team_stats,
        {
            list(team_names)[0]: metadata["home_score"],
            list(team_names)[1]: metadata["away_score"],
        },
        metadata["match_number"],
    )
    goal_count = sum(event["event_type"] == "GOAL" for event in events)
    expected_goals = metadata["home_score"] + metadata["away_score"]
    if goal_count != expected_goals:
        raise ValueError(
            f"Expected {expected_goals} goals from final score, parsed {goal_count}"
        )
    played_lookup = {
        (stat["team_code"], stat["shirt_number"]): stat for stat in player_stats
    }
    for player in lineups:
        stat = played_lookup.get((player["team_code"], player["shirt_number"]))
        player["played"] = stat is not None
        player["minutes_played"] = stat["minutes_played"] if stat else 0
    source_text = "\n".join(page_texts)
    _, repaired_ligature_tokens = repair_verified_pdf_ligatures(source_text)
    version_matches = re.findall(r"Version\s+(\d+)", source_text)
    version = int(version_matches[0]) if version_matches else None
    source_payload = {
        "provider": "FIFA_MATCH_REPORT",
        "page_count": len(page_texts),
        "version": version,
        **(source or {}),
    }
    if repaired_ligature_tokens:
        source_payload.update(
            {
                "extraction_warnings": ["PDF_LIGATURE_REPAIRED"],
                "ligature_repaired_tokens": repaired_ligature_tokens,
            }
        )
    return {
        "source": source_payload,
        "match": metadata,
        "team_codes": list(team_names),
        "lineups": lineups,
        "player_statistics": player_stats,
        "team_statistics": team_stats,
        "events": events,
        "penalty_shootout_pairs": shootout_pairs,
    }


def parse_match_report_pdf(path: Path, source_url: str) -> dict[str, Any]:
    reader = PdfReader(path)
    page_texts = [page.extract_text(extraction_mode="layout") for page in reader.pages]
    return parse_match_report_pages(
        page_texts,
        {
            "url": source_url,
            "file": source_path(path),
            "sha256": sha256_file(path),
        },
    )
