"""Run Q152 against an isolated production frontend, FastAPI server and worker functions."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

import absences
import bookmarks
import calendar_cases
import citations
import connections
import device
import diary
import entries
import gesture
import growth
import handoff
import lab
import leaders
import lifecycle
import market
import membership
import minutes
import reconcile
import research
import signals
import timeline
import trades
import us
import us_options
import us_personal
import us_research
import workbench
from desk import Desk
from isolated import api_server, isolate, origin, unused_port, workstation
from playwright.sync_api import sync_playwright

CASES = {
    "1": market.comparison,
    "1-roles": leaders.leaders,
    "1-links": bookmarks.bookmarks,
    "1-minutes": minutes.minutes,
    "1-chain": connections.connections,
    "1-touch": market.comparison,
    "1-sizing": workbench.sizing,
    "1-linked": workbench.linked,
    "1-keyboard": workbench.keyboard,
    "1-tabs": workbench.tabs,
    "1-tools-touch": workbench.tools,
    "1-device-touch": device.device,
    "1-swipe-touch": gesture.swipe_and_preview,
    "1-cycles": lifecycle.cycles,
    "2": timeline.stages,
    "2-calendar": calendar_cases.calendar,
    "2-focus": timeline.priorities,
    "2-signals": signals.signals,
    "3": research.archive,
    "3-lab": lab.versions,
    "3-cycles": research.cycles,
    "3-events": research.event_window,
    "3-events-touch": research.event_window,
    "4": trades.triggered,
    "4-entries": entries.shared_plan,
    "4-away": absences.return_summary,
    "5": trades.manual,
    "5-diary": diary.diary,
    "5-review": diary.revision,
    "5-cite": diary.cite,
    "5-statement": reconcile.statement,
    "5-growth": growth.attribution,
    "5-trail": trades.holding_trail,
    "6": research.follow,
    "6-touch": research.touch_queue,
    "6-handoff": handoff.handoff,
    "6-citations": citations.citations,
    "6-interrupted": citations.interrupted,
    "6-worker": handoff.background,
    "6-worker-touch": handoff.background,
    "7": us.sandbox,
    "7-draft-touch": us_options.draft,
    "7-earnings-touch": us_research.earnings,
    "7-personal-touch": us_personal.personal,
    "7-retry": us_options.retry_submission,
    "7-price-touch": us_options.assumptions,
    "7-stress-touch": us_options.scenarios,
    "8": membership.invite,  # Changes registration mode. Must stay last.
}


def run(root: Path, channel: str, cases: list[str]) -> None:
    web, api = unused_port(), unused_port()
    while api == web:
        api = unused_port()
    secret = isolate(root, web)
    with workstation(root, api, web), api_server(api) as db, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=channel or None, headless=True)
        try:
            for name, case in CASES.items():
                if cases and name not in cases:
                    continue
                start = time.monotonic()
                print(f"Q152 {name} {case.__name__}", flush=True)
                with Desk(
                    browser, origin(web), db, secret, mobile=name.endswith("-touch"),
                    allow_install=case is device.device,
                ) as d:
                    case(d)
                print(f"PASS {name} ({time.monotonic() - start:.1f}s)", flush=True)
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=CASES, help="repeat to run a subset")
    parser.add_argument("--channel", default="chrome", help="browser channel; empty uses Playwright Chromium")
    options = parser.parse_args()
    cwd = Path.cwd()
    if not options.channel and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
        default = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache")
        cache = Path(os.getenv("XDG_CACHE_HOME", default))
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cache / "ms-playwright")
    with tempfile.TemporaryDirectory(prefix="pgc-journeys-") as tmp:
        try:
            run(Path(tmp).resolve(), options.channel, options.case)
        except Exception as error:
            # Playwright exceptions can include field values and request details.
            print(f"FAIL {type(error).__name__}", file=sys.stderr)
            for frame in traceback.extract_tb(error.__traceback__):
                if Path(frame.filename).resolve().parent == Path(__file__).resolve().parent:
                    print(f"  {Path(frame.filename).name}:{frame.lineno} {frame.name}", file=sys.stderr)
            return 1
        finally:
            os.chdir(cwd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
