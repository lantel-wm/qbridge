#!/usr/bin/env python

from pathlib import Path

import qlib
from qlib.constant import REG_CN
from qlib.data import D


def main():
    provider_uri = str(Path(__file__).resolve().parents[1] / "data/qlib_bin_daily_hfq")
    qlib.init(provider_uri=provider_uri, region=REG_CN, kernels=1)

    df = D.features(
        D.instruments("all"),
        ["$close", "$factor"],
        start_time="2024-01-02",
        end_time="2024-01-05",
    )
    if df.empty:
        raise SystemExit("provider smoke check returned an empty dataframe")

    print(df.head())
    print("rows:", len(df))


if __name__ == "__main__":
    main()
