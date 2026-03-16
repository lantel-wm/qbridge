#!/usr/bin/env python3

from __future__ import annotations

import argparse

from pathlib import Path

import qlib
from qlib.constant import REG_CN
from qlib.data import D


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a simple qlib provider smoke check.")
    parser.add_argument("--market", default="all", help="qlib market name to query.")
    return parser.parse_args()


def main():
    args = parse_args()
    provider_uri = str(Path(__file__).resolve().parents[1] / "data/qlib_bin_daily_hfq")
    qlib.init(provider_uri=provider_uri, region=REG_CN, kernels=1)

    df = D.features(
        D.instruments(args.market),
        ["$close", "$factor"],
        start_time="2024-01-02",
        end_time="2024-01-05",
    )
    if df.empty:
        raise SystemExit(f"provider smoke check returned an empty dataframe for market={args.market}")

    print(f"market: {args.market}")
    print(df.head())
    print("rows:", len(df))


if __name__ == "__main__":
    main()
