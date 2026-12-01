#!/usr/bin/env python3
"""Generate a monthly public-commit chart for the GitHub profile README."""

from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape

USERNAME = "duartexz-dev"
SEARCH_URL = "https://api.github.com/search/commits"
ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "monthly_commits.json"
SVG_PATH = ROOT / "assets" / "monthly-commits.svg"

WIDTH = 880
HEIGHT = 336
MONTHS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def fetch_monthly_commits(year: int, today: dt.date) -> list[dict]:
    """Count commits authored by the profile account in each month.

    GitHub's commit search returns public repository results. The
    committer-date qualifier assigns each commit to its commit month.
    """
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    months: list[dict] = []

    for month_number, label in enumerate(MONTHS, start=1):
        first_day = dt.date(year, month_number, 1)

        # Future months are displayed as zero without querying GitHub.
        if first_day > today:
            count = 0
        else:
            last_day_number = calendar.monthrange(year, month_number)[1]
            last_day = min(
                dt.date(year, month_number, last_day_number),
                today,
            )
            query = (
                f"author:{USERNAME} "
                f"committer-date:{first_day.isoformat()}..{last_day.isoformat()}"
            )
            params = urlencode({"q": query, "per_page": 1})
            request = Request(
                f"{SEARCH_URL}?{params}",
                headers={
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "duartexz-profile-monthly-commits/1.0",
                    **(
                        {"Authorization": f"Bearer {token}"}
                        if token
                        else {}
                    ),
                },
            )

            try:
                with urlopen(request, timeout=30) as response:
                    payload = json.load(response)
            except Exception as error:
                raise RuntimeError(
                    f"Could not fetch public commits for {label} {year}: {error}"
                ) from error

            if payload.get("incomplete_results"):
                raise RuntimeError(
                    f"GitHub returned incomplete commit-search results for {label} {year}."
                )

            count = int(payload["total_count"])
            if count >= 1000:
                raise RuntimeError(
                    f"GitHub's search result cap was reached for {label} {year}; "
                    "split this month into smaller date ranges before publishing."
                )

            # Unauthenticated GitHub search is limited to 10 requests per minute.
            if not token and month_number < 12:
                time.sleep(6.5)

        months.append({
            "month": month_number,
            "label": label,
            "commits": count,
        })

    return months


def build_data(months: list[dict], year: int) -> dict:
    peak_commits = max((month["commits"] for month in months), default=0)
    peak_months = [
        month["label"]
        for month in months
        if peak_commits > 0 and month["commits"] == peak_commits
    ]

    return {
        "username": USERNAME,
        "year": year,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "metric": "public_commits",
        "source": "GitHub commit search, filtered by author and committer date",
        "months": months,
        "peak_months": peak_months,
        "peak_commits": peak_commits,
    }


def render_svg(data: dict) -> str:
    months = data["months"]
    max_commits = max((item["commits"] for item in months), default=0)
    scale_max = max(max_commits, 1)
    peak_months = set(data.get("peak_months", []))

    plot_left = 62
    plot_right = 838
    plot_top = 125
    plot_bottom = 254
    plot_height = plot_bottom - plot_top
    slot_width = (plot_right - plot_left) / 12
    bar_width = 36

    grid_lines: list[str] = []
    for fraction in (0, 0.25, 0.5, 0.75, 1):
        y = plot_bottom - plot_height * fraction
        label = round(scale_max * fraction)
        grid_lines.append(
            f'<line x1="{plot_left}" y1="{y:.1f}" x2="{plot_right}" '
            f'y2="{y:.1f}" stroke="#252525" stroke-width="1"/>'
            f'<text x="{plot_left - 12}" y="{y + 4:.1f}" text-anchor="end" '
            f'class="axis">{label:,}</text>'
        )

    bars: list[str] = []
    for index, item in enumerate(months):
        count = int(item["commits"])
        x = plot_left + index * slot_width + (slot_width - bar_width) / 2
        bar_height = (count / scale_max) * (plot_height - 8)
        if count == 0:
            bar_height = 2
        y = plot_bottom - bar_height

        if count == 0:
            fill = "#161b22"
        elif item["label"] in peak_months:
            fill = "#39d353"
        elif count / scale_max >= 0.70:
            fill = "#26a641"
        elif count / scale_max >= 0.35:
            fill = "#006d32"
        else:
            fill = "#0e4429"

        value_y = max(plot_top - 7, y - 9)
        bars.append(
            f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{bar_width}" '
            f'height="{bar_height:.1f}" rx="5" fill="{fill}">'
            f'<title>{escape(item["label"])} {data["year"]}: '
            f'{count:,} public commits</title></rect>'
            f'<text x="{x + bar_width / 2:.1f}" y="{value_y:.1f}" '
            f'text-anchor="middle" class="value">{count:,}</text>'
            f'<text x="{x + bar_width / 2:.1f}" y="279" '
            f'text-anchor="middle" class="month">{item["label"].upper()}</text></g>'
        )

    if data["peak_months"]:
        peak_label = " / ".join(label.upper() for label in data["peak_months"])
        peak_title = f'PEAK MONTH · {peak_label}'
        peak_value = f'{data["peak_commits"]:,} COMMITS'
    else:
        peak_title = "NO PUBLIC COMMITS YET"
        peak_value = ""

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}"
  viewBox="0 0 {WIDTH} {HEIGHT}" role="img"
  aria-label="Monthly public commits by {USERNAME} in {data["year"]}">
  <title>Monthly commits — {USERNAME} — {data["year"]}</title>
  <style>
    .title {{
      fill: #FFFFFF;
      font: 34px "Instrument Serif", Georgia, "Times New Roman", serif;
    }}
    .muted {{
      fill: #A0A0A0;
      font: 11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    .mono {{
      font-family: "SFMono-Regular", Consolas, monospace;
      letter-spacing: .5px;
    }}
    .peak {{
      fill: #7ee787;
      font: 11px "SFMono-Regular", Consolas, monospace;
      letter-spacing: .7px;
    }}
    .axis {{
      fill: #777777;
      font: 9px "SFMono-Regular", Consolas, monospace;
    }}
    .value {{
      fill: #D7D7D7;
      font: 10px "SFMono-Regular", Consolas, monospace;
    }}
    .month {{
      fill: #A0A0A0;
      font: 10px "SFMono-Regular", Consolas, monospace;
      letter-spacing: .5px;
    }}
  </style>
  <rect width="100%" height="100%" rx="16" fill="#050505"/>
  <rect x=".5" y=".5" width="{WIDTH - 1}" height="{HEIGHT - 1}" rx="16"
    fill="none" stroke="#292929"/>
  <text x="42" y="55" class="title">Commit activity</text>
  <text x="43" y="78" class="muted mono">PUBLIC COMMITS · {data["year"]}</text>
  <text x="{WIDTH - 42}" y="49" text-anchor="end" class="peak">{escape(peak_title)}</text>
  <text x="{WIDTH - 42}" y="68" text-anchor="end" class="muted mono">{escape(peak_value)}</text>
  {''.join(grid_lines)}
  {''.join(bars)}
  <line x1="42" y1="300" x2="{WIDTH - 42}" y2="300" stroke="#292929"/>
  <text x="42" y="319" class="muted mono">PUBLIC REPOSITORIES · UPDATED DAILY</text>
  <text x="{WIDTH - 42}" y="319" text-anchor="end" class="muted mono">AUTHOR: @{USERNAME.upper()}</text>
</svg>'''


def main() -> None:
    today = dt.datetime.now(dt.timezone.utc).date()
    months = fetch_monthly_commits(today.year, today)
    data = build_data(months, today.year)

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    SVG_PATH.parent.mkdir(parents=True, exist_ok=True)

    DATA_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    SVG_PATH.write_text(render_svg(data), encoding="utf-8")

    peak = " / ".join(data["peak_months"]) or "none"
    print(
        f"Updated monthly commits for {USERNAME}: "
        f"peak month {peak} ({data['peak_commits']:,} public commits)."
    )


if __name__ == "__main__":
    main()
