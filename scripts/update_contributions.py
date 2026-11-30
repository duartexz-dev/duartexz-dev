#!/usr/bin/env python3
"""Build a black-and-white contribution card from GitHub's public profile calendar."""

from __future__ import annotations

import datetime as dt
import json
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

USERNAME = "duartexz-dev"
PROFILE_URL = f"https://github.com/users/{USERNAME}/contributions"
ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "contributions.json"
SVG_PATH = ROOT / "assets" / "contributions.svg"

WIDTH = 880
CELL = 12
GAP = 3
STEP = CELL + GAP
GRID_X = 42
GRID_Y = 108
PALETTE = ["#181818", "#3B3B3B", "#666666", "#999999", "#CECECE", "#FFFFFF"]


def count_from_text(value: str) -> int | None:
    normalized = " ".join(value.split())
    if re.search(r"\bno contributions\b", normalized, re.IGNORECASE):
        return 0
    match = re.search(r"\b([\d,]+)\s+contributions?\b", normalized, re.IGNORECASE)
    if match:
        return int(match.group(1).replace(",", ""))
    return None


class CalendarParser(HTMLParser):
    """Read each calendar cell and its matching GitHub tooltip."""

    def __init__(self) -> None:
        super().__init__()
        self.days: list[dict] = []
        self.by_id: dict[str, dict] = {}
        self.tooltip_for: str | None = None
        self.tooltip_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)

        if tag == "td" and attributes.get("data-date"):
            item = {
                "date": attributes["data-date"],
                "count": count_from_text(attributes.get("aria-label") or ""),
            }
            self.days.append(item)
            cell_id = attributes.get("id")
            if cell_id:
                self.by_id[cell_id] = item

        elif tag == "tool-tip":
            self.tooltip_for = attributes.get("for")
            self.tooltip_text = []

    def handle_data(self, data: str) -> None:
        if self.tooltip_for is not None:
            self.tooltip_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip" and self.tooltip_for is not None:
            item = self.by_id.get(self.tooltip_for)
            if item is not None and item["count"] is None:
                item["count"] = count_from_text(" ".join(self.tooltip_text))
            self.tooltip_for = None
            self.tooltip_text = []


def fetch_days() -> list[dict]:
    request = Request(
        PROFILE_URL,
        headers={
            "User-Agent": "duartexz-profile-contribution-card/1.0",
            "Accept": "text/html",
        },
    )
    with urlopen(request, timeout=30) as response:
        page = response.read().decode("utf-8", errors="replace")

    parser = CalendarParser()
    parser.feed(page)
    days = sorted(parser.days, key=lambda item: item["date"])

    if not days:
        raise RuntimeError("GitHub did not return contribution calendar cells.")
    if any(day["count"] is None for day in days):
        raise RuntimeError("Some contribution counts could not be read from GitHub's calendar.")

    return days


def streak_lengths(days: list[dict]) -> tuple[int, int]:
    today = dt.datetime.now(dt.timezone.utc).date()
    current_index = len(days) - 1

    # GitHub's current-day cell is still in progress, so a zero today
    # does not interrupt a streak that ended yesterday.
    if current_index >= 0:
        latest_date = dt.date.fromisoformat(days[current_index]["date"])
        if latest_date == today and days[current_index]["count"] == 0:
            current_index -= 1

    current = 0
    index = current_index
    while index >= 0 and days[index]["count"] > 0:
        current += 1
        index -= 1

    longest = 0
    run = 0
    for day in days:
        if day["count"] > 0:
            run += 1
            longest = max(longest, run)
        else:
            run = 0

    return current, longest


def build_data(days: list[dict]) -> dict:
    total = sum(day["count"] for day in days)
    active_days = sum(day["count"] > 0 for day in days)
    best_day = max(days, key=lambda day: day["count"])
    current_streak, longest_streak = streak_lengths(days)

    monthly_totals: dict[str, int] = {}
    for day in days:
        month = day["date"][:7]
        monthly_totals[month] = monthly_totals.get(month, 0) + day["count"]

    now = dt.datetime.now(dt.timezone.utc)
    return {
        "username": USERNAME,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "range": {"start": days[0]["date"], "end": days[-1]["date"]},
        "total_contributions": total,
        "active_days": active_days,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "best_day": best_day,
        "monthly": [
            {"month": month, "total": count}
            for month, count in sorted(monthly_totals.items())
        ],
        "days": days,
    }


def level_for(count: int) -> int:
    if count == 0:
        return 0
    if count <= 5:
        return 1
    if count <= 15:
        return 2
    if count <= 30:
        return 3
    if count <= 50:
        return 4
    return 5


def placeholder_days() -> list[dict]:
    """Keep the card visually complete in the PR before its first live sync."""
    end = dt.datetime.now(dt.timezone.utc).date()
    start = end - dt.timedelta(days=364)
    return [
        {"date": (start + dt.timedelta(days=offset)).isoformat(), "count": 0}
        for offset in range(365)
    ]


def render_svg(data: dict) -> str:
    days = data.get("days") or placeholder_days()
    pending = not bool(data.get("days"))

    first = dt.date.fromisoformat(days[0]["date"])
    leading_days = (first.weekday() + 1) % 7  # Sunday is the first row.
    columns = (len(days) + leading_days + 6) // 7
    right_edge = GRID_X + columns * STEP - GAP
    grid_bottom = GRID_Y + 7 * STEP

    cells: list[str] = []
    months: list[tuple[int, str]] = []
    seen_months: set[tuple[int, int]] = set()

    for index, day in enumerate(days):
        column, row = divmod(index + leading_days, 7)
        date = dt.date.fromisoformat(day["date"])
        month_key = (date.year, date.month)
        if date.day <= 7 and month_key not in seen_months:
            seen_months.add(month_key)
            months.append((column, date.strftime("%b")))

        count = int(day["count"])
        delay = column * 0.012 + row * 0.018
        cells.append(
            f'<rect class="cell" x="{GRID_X + column * STEP}" '
            f'y="{GRID_Y + row * STEP}" width="{CELL}" height="{CELL}" '
            f'rx="3" fill="{PALETTE[level_for(count)]}" '
            f'style="animation-delay:{delay:.3f}s">'
            f'<title>{escape(day["date"])}: {count} contribution'
            f'{"s" if count != 1 else ""}</title></rect>'
        )

    month_labels = "".join(
        f'<text x="{GRID_X + column * STEP}" y="{GRID_Y - 14}" '
        f'class="muted mono">{label}</text>'
        for column, label in months
    )

    legend_y = grid_bottom + 22
    legend_x = right_edge - 126
    legend_cells = "".join(
        f'<rect x="{legend_x + index * 14}" y="{legend_y - 10}" '
        f'width="11" height="11" rx="2.5" fill="{color}"/>'
        for index, color in enumerate(PALETTE)
    )

    if pending:
        footer = (
            '<text x="42" y="276" class="muted mono">'
            'FIRST LIVE SYNC RUNS AFTER THIS CHANGE IS MERGED</text>'
        )
        status = "INITIAL SYNC PENDING"
        height = 294
    else:
        metrics = [
            ("CONTRIBUTIONS", f'{data["total_contributions"]:,}'),
            ("ACTIVE DAYS", str(data["active_days"])),
            ("CURRENT STREAK", f'{data["current_streak"]} days'),
            ("LONGEST STREAK", f'{data["longest_streak"]} days'),
        ]
        metric_parts = []
        metric_width = 198
        for index, (label, value) in enumerate(metrics):
            x = 42 + index * metric_width
            metric_parts.append(
                f'<text x="{x}" y="268" class="metric-value">{escape(value)}</text>'
                f'<text x="{x}" y="286" class="muted mono">{label}</text>'
            )
        footer = "".join(metric_parts)
        status = "REFRESHED DAILY"
        height = 304

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}"
  viewBox="0 0 {WIDTH} {height}" role="img"
  aria-label="GitHub contribution history for {USERNAME}, in white on black">
  <title>Every day, in white — {USERNAME}'s GitHub contributions</title>
  <style>
    @keyframes reveal {{
      from {{ opacity: 0; transform: translateY(-4px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    .cell {{
      opacity: 0;
      animation: reveal .38s cubic-bezier(.2,.8,.2,1) both;
    }}
    .title {{
      fill: #FFFFFF;
      font: 36px "Instrument Serif", Georgia, "Times New Roman", serif;
    }}
    .muted {{
      fill: #A0A0A0;
      font: 11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    .mono {{
      font-family: "SFMono-Regular", Consolas, monospace;
      letter-spacing: .5px;
    }}
    .metric-value {{
      fill: #FFFFFF;
      font: 22px "Instrument Serif", Georgia, "Times New Roman", serif;
    }}
    @media (prefers-reduced-motion: reduce) {{
      .cell {{ animation: none !important; opacity: 1 !important; }}
    }}
  </style>
  <rect width="100%" height="100%" rx="16" fill="#050505"/>
  <rect x=".5" y=".5" width="{WIDTH - 1}" height="{height - 1}" rx="16"
    fill="none" stroke="#292929"/>
  <text x="42" y="58" class="title">Every day, <tspan font-style="italic">in white</tspan></text>
  <text x="{WIDTH - 42}" y="56" text-anchor="end" class="muted mono">{status}</text>
  {month_labels}
  {''.join(cells)}
  <g>
    <text x="{legend_x - 10}" y="{legend_y}" text-anchor="end" class="muted mono">LESS</text>
    {legend_cells}
    <text x="{legend_x + 6 * 14 + 18}" y="{legend_y}" class="muted mono">MORE</text>
  </g>
  <line x1="42" y1="250" x2="{WIDTH - 42}" y2="250" stroke="#292929"/>
  {footer}
</svg>'''


def main() -> None:
    days = fetch_days()
    data = build_data(days)

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SVG_PATH.parent.mkdir(parents=True, exist_ok=True)

    DATA_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    SVG_PATH.write_text(render_svg(data), encoding="utf-8")

    print(
        f"Updated {USERNAME}: {data['total_contributions']:,} contributions, "
        f"{data['current_streak']} current streak, "
        f"{data['longest_streak']} longest streak."
    )


if __name__ == "__main__":
    main()
