import argparse
import os
from datetime import datetime
from pathlib import Path

import akshare as ak
import pandas as pd


PROXY_ENV_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


def normalize_qlib_symbol(symbol: str) -> str:
    symbol = symbol.strip()
    upper = symbol.upper()
    if upper.startswith(("SH", "SZ")):
        return upper
    if upper.isdigit() and len(upper) == 6:
        return f"SH{upper}"
    raise ValueError(f"unsupported symbol format: {symbol}")


def to_akshare_symbol(qlib_symbol: str) -> str:
    return qlib_symbol.lower()


def default_output_path(qlib_symbol: str) -> Path:
    root_dir = Path(__file__).resolve().parents[1]
    return root_dir / "data" / "qlib_csv_daily_hfq" / f"{qlib_symbol}.csv"


def disable_proxy():
    for key in PROXY_ENV_KEYS:
        os.environ.pop(key, None)


def build_qlib_index_frame(raw_df: pd.DataFrame) -> pd.DataFrame:
    df = raw_df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    numeric_cols = ["open", "high", "low", "close", "volume"]
    for column in numeric_cols:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    df["factor"] = 1.0
    df["turnover_rate"] = 0.0
    return df.loc[:, ["date", "open", "high", "low", "close", "volume", "factor", "turnover_rate"]]


def download_index_daily(symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
    qlib_symbol = normalize_qlib_symbol(symbol)
    ak_symbol = to_akshare_symbol(qlib_symbol)
    raw_df = ak.stock_zh_index_daily(symbol=ak_symbol)
    if raw_df.empty:
        raise ValueError(f"no data returned for {qlib_symbol}")

    df = build_qlib_index_frame(raw_df)
    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)
    mask = (pd.to_datetime(df["date"]) >= start_ts) & (pd.to_datetime(df["date"]) <= end_ts)
    filtered = df.loc[mask].reset_index(drop=True)
    if filtered.empty:
        raise ValueError(f"no rows left for {qlib_symbol} in [{start_date}, {end_date}]")
    return filtered


def download_index_daily_to_csv(
    symbol: str = "SH000300",
    start_date: str = "2005-01-01",
    end_date: str | None = None,
    output: str | None = None,
    disable_proxy_env: bool = False,
) -> Path:
    if disable_proxy_env:
        disable_proxy()

    qlib_symbol = normalize_qlib_symbol(symbol)
    if end_date is None:
        end_date = datetime.now().strftime("%Y-%m-%d")

    df = download_index_daily(qlib_symbol, start_date=start_date, end_date=end_date)
    output_path = Path(output) if output is not None else default_output_path(qlib_symbol)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    return output_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Download index daily data via AkShare into qlib CSV format.")
    parser.add_argument("--symbol", default="SH000300", help="Index symbol, e.g. SH000300 or sh000300")
    parser.add_argument("--start-date", default="2005-01-01", help="Inclusive start date in YYYY-MM-DD format")
    parser.add_argument("--end-date", default=None, help="Inclusive end date in YYYY-MM-DD format")
    parser.add_argument("--output", default=None, help="Output CSV path")
    parser.add_argument(
        "--disable-proxy",
        action="store_true",
        help="Unset HTTP(S)_PROXY and ALL_PROXY before requesting data",
    )
    return parser


def main():
    args = build_parser().parse_args()
    output_path = download_index_daily_to_csv(
        symbol=args.symbol,
        start_date=args.start_date,
        end_date=args.end_date,
        output=args.output,
        disable_proxy_env=args.disable_proxy,
    )
    print(output_path)


if __name__ == "__main__":
    main()
