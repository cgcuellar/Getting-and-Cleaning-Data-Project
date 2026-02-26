#!/usr/bin/env python3
"""Analyze a VWAP pullback-and-reclaim thesis for small-cap stocks.

Strategy definition (per symbol/day):
1) Premarket has a surge (default >= 15%)
2) During regular session, price trades below VWAP (calculated from premarket start)
3) After the first below-VWAP event, price reaches premarket high (or above)

Input CSV requirements:
- One row per bar (e.g., 1-min, 5-min)
- Required columns (exact names):
    time, open, high, low, close, volume, symbol, date
- Example:
    time=09:35:00, date=2024-01-02
- Naive date/time values are interpreted in --timezone.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, time
from statistics import mean
from typing import Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo


@dataclass
class Bar:
    symbol: str
    dt: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    vwap: Optional[float] = None


@dataclass
class DayResult:
    symbol: str
    session_date: str
    has_premarket_data: bool
    surged: bool
    surge_pct: Optional[float]
    premarket_high: Optional[float]
    premarket_low: Optional[float]
    first_below_vwap_at: Optional[str]
    reclaimed_premarket_high: Optional[bool]


def _parse_datetime(date_raw: str, time_raw: str, tz: ZoneInfo) -> datetime:
    date_raw = date_raw.strip()
    time_raw = time_raw.strip()
    dt = datetime.fromisoformat(f"{date_raw}T{time_raw}")
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def load_bars(csv_path: str, tz_name: str) -> List[Bar]:
    tz = ZoneInfo(tz_name)
    bars: List[Bar] = []
    with open(csv_path, "r", newline="") as f:
        reader = csv.DictReader(f)
        required = {"time", "open", "high", "low", "close", "volume", "symbol", "date"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError(f"CSV must include columns: {sorted(required)}")

        for row in reader:
            bars.append(
                Bar(
                    symbol=row["symbol"].strip(),
                    dt=_parse_datetime(row["date"], row["time"], tz),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]),
                )
            )

    bars.sort(key=lambda b: (b.symbol, b.dt))
    return bars


def _in_window(dt: datetime, start: time, end: time) -> bool:
    t = dt.timetz().replace(tzinfo=None)
    return start <= t <= end


def _group_by_symbol_and_day(bars: Sequence[Bar]) -> Dict[Tuple[str, str], List[Bar]]:
    grouped: Dict[Tuple[str, str], List[Bar]] = {}
    for bar in bars:
        key = (bar.symbol, bar.dt.date().isoformat())
        grouped.setdefault(key, []).append(bar)
    return grouped


def _surge_pct(premarket_bars: Sequence[Bar], baseline: str) -> Optional[float]:
    if not premarket_bars:
        return None
    pm_high = max(b.high for b in premarket_bars)
    if baseline == "open":
        ref = premarket_bars[0].open
    elif baseline == "low":
        ref = min(b.low for b in premarket_bars)
    else:
        raise ValueError("baseline must be 'open' or 'low'")

    if ref <= 0:
        return None
    return (pm_high - ref) / ref


def calculate_vwap(
    bars: Sequence[Bar],
    vwap_start: str = "04:00",
    vwap_end: str = "16:00",
) -> None:
    """Calculate and set rolling VWAP on each bar in-place.

    VWAP is reset per symbol/day and accumulates from vwap_start through vwap_end
    (default includes premarket + regular session).
    """
    for bar in bars:
        bar.vwap = None

    grouped = _group_by_symbol_and_day(bars)
    start = time.fromisoformat(vwap_start)
    end = time.fromisoformat(vwap_end)

    for _, day_bars in grouped.items():
        bars_for_vwap = [b for b in day_bars if _in_window(b.dt, start, end)]
        cum_pv = 0.0
        cum_vol = 0.0
        for bar in bars_for_vwap:
            if bar.volume <= 0:
                bar.vwap = None
                continue
            cum_pv += bar.close * bar.volume
            cum_vol += bar.volume
            bar.vwap = (cum_pv / cum_vol) if cum_vol > 0 else None


def _first_below_vwap_time(regular_bars: Sequence[Bar]) -> Optional[datetime]:
    for bar in regular_bars:
        if bar.vwap is None:
            continue
        if bar.low < bar.vwap:
            return bar.dt
    return None


def analyze(
    bars: Sequence[Bar],
    surge_threshold: float = 0.15,
    surge_baseline: str = "low",
    premarket_start: str = "04:00",
    premarket_end: str = "09:29",
    regular_start: str = "09:30",
    regular_end: str = "16:00",
) -> List[DayResult]:
    calculate_vwap(bars, vwap_start=premarket_start, vwap_end=regular_end)

    pm_start = time.fromisoformat(premarket_start)
    pm_end = time.fromisoformat(premarket_end)
    r_start = time.fromisoformat(regular_start)
    r_end = time.fromisoformat(regular_end)

    results: List[DayResult] = []
    for (symbol, day), day_bars in _group_by_symbol_and_day(bars).items():
        premarket = [b for b in day_bars if _in_window(b.dt, pm_start, pm_end)]
        regular = [b for b in day_bars if _in_window(b.dt, r_start, r_end)]

        pm_high = max((b.high for b in premarket), default=None)
        pm_low = min((b.low for b in premarket), default=None)
        surge = _surge_pct(premarket, surge_baseline)
        surged = surge is not None and surge >= surge_threshold

        first_below = _first_below_vwap_time(regular) if surged else None
        reclaimed: Optional[bool] = None
        if surged and first_below and pm_high is not None:
            reclaimed = any(b.dt > first_below and b.high >= pm_high for b in regular)

        results.append(
            DayResult(
                symbol=symbol,
                session_date=day,
                has_premarket_data=bool(premarket),
                surged=surged,
                surge_pct=surge,
                premarket_high=pm_high,
                premarket_low=pm_low,
                first_below_vwap_at=first_below.isoformat() if first_below else None,
                reclaimed_premarket_high=reclaimed,
            )
        )

    results.sort(key=lambda x: (x.symbol, x.session_date))
    return results


def summarize(results: Sequence[DayResult]) -> str:
    setup_days = [r for r in results if r.surged]
    valid_signal_days = [r for r in setup_days if r.first_below_vwap_at is not None]
    wins = [r for r in valid_signal_days if r.reclaimed_premarket_high is True]

    setup_n = len(setup_days)
    signal_n = len(valid_signal_days)
    win_n = len(wins)
    setup_rate = (signal_n / setup_n * 100.0) if setup_n else 0.0
    win_rate = (win_n / signal_n * 100.0) if signal_n else 0.0

    surges = [r.surge_pct for r in setup_days if r.surge_pct is not None]
    avg_surge = mean(surges) * 100.0 if surges else 0.0

    return (
        f"Setup days (surged premarket): {setup_n}\n"
        f"Signal days (went below VWAP): {signal_n} ({setup_rate:.2f}% of setup days)\n"
        f"Success days (reclaimed PM high): {win_n} ({win_rate:.2f}% of signal days)\n"
        f"Average premarket surge on setup days: {avg_surge:.2f}%"
    )


def write_results_csv(results: Sequence[DayResult], output_csv: str) -> None:
    with open(output_csv, "w", newline="") as f:
        fieldnames = [
            "symbol",
            "session_date",
            "has_premarket_data",
            "surged",
            "surge_pct",
            "premarket_high",
            "premarket_low",
            "first_below_vwap_at",
            "reclaimed_premarket_high",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(r.__dict__)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input_csv", help="Input OHLCV CSV")
    p.add_argument("--output-csv", default="vwap_strategy_results.csv", help="Per-day result CSV")
    p.add_argument("--timezone", default="America/New_York", help="Timezone for naive datetimes")
    p.add_argument("--surge-threshold", type=float, default=0.15, help="Premarket surge threshold (e.g., 0.15 = 15%%)")
    p.add_argument(
        "--surge-baseline",
        choices=["open", "low"],
        default="low",
        help="Baseline for surge%%: first premarket open or premarket low",
    )
    p.add_argument("--premarket-start", default="04:00")
    p.add_argument("--premarket-end", default="09:29")
    p.add_argument("--regular-start", default="09:30")
    p.add_argument("--regular-end", default="16:00")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    bars = load_bars(args.input_csv, args.timezone)
    results = analyze(
        bars,
        surge_threshold=args.surge_threshold,
        surge_baseline=args.surge_baseline,
        premarket_start=args.premarket_start,
        premarket_end=args.premarket_end,
        regular_start=args.regular_start,
        regular_end=args.regular_end,
    )
    write_results_csv(results, args.output_csv)
    print(summarize(results))
    print(f"\nDetailed results written to: {args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
