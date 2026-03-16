#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
from pathlib import Path


DEFAULT_MARKET = "ashare_mainboard_no_st"
ST_NAME_PREFIXES = ("*ST", "ST", "S*ST", "SST")
NORMALIZE_TRANSLATION = str.maketrans(
    {
        "＊": "*",
        "Ｓ": "S",
        "Ｔ": "T",
        "　": "",
        " ": "",
    }
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a filtered qlib instruments file from stock info CSV.")
    parser.add_argument("--stock-info-csv", required=True, help="Path to data/ashare_stock_info.csv.")
    parser.add_argument("--source-instruments", required=True, help="Path to qlib instruments/all.txt.")
    parser.add_argument(
        "--output-market",
        default=DEFAULT_MARKET,
        help=f"Custom qlib market name. Default: {DEFAULT_MARKET}.",
    )
    parser.add_argument(
        "--output-dir",
        help="Directory to write <output-market>.txt. Defaults to the parent directory of --source-instruments.",
    )
    return parser.parse_args()


def normalize_name(value: str) -> str:
    return (value or "").strip().upper().translate(NORMALIZE_TRANSLATION)


def is_allowed_prefix(qlib_symbol: str) -> bool:
    return qlib_symbol.startswith(("SH60", "SZ000", "SZ002"))


def is_st_name(name: str, security_name: str) -> bool:
    normalized = normalize_name(name)
    normalized_security = normalize_name(security_name)
    return normalized.startswith(ST_NAME_PREFIXES) or normalized_security.startswith(ST_NAME_PREFIXES)


def load_allowed_symbols(stock_info_csv: Path) -> tuple[set[str], dict[str, int]]:
    allowed_symbols: set[str] = set()
    stats = {
        "csv_rows": 0,
        "excluded_prefix": 0,
        "excluded_st": 0,
        "eligible_symbols": 0,
    }

    with stock_info_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required_fields = {"qlib_symbol", "name", "security_name"}
        missing_fields = required_fields - set(reader.fieldnames or [])
        if missing_fields:
            missing_display = ", ".join(sorted(missing_fields))
            raise ValueError(f"stock info CSV is missing required columns: {missing_display}")

        for row in reader:
            stats["csv_rows"] += 1
            qlib_symbol = (row.get("qlib_symbol") or "").strip().upper()
            if not qlib_symbol:
                continue

            if not is_allowed_prefix(qlib_symbol):
                stats["excluded_prefix"] += 1
                continue

            if is_st_name(row.get("name", ""), row.get("security_name", "")):
                stats["excluded_st"] += 1
                continue

            allowed_symbols.add(qlib_symbol)

    stats["eligible_symbols"] = len(allowed_symbols)
    return allowed_symbols, stats


def filter_instruments_file(
    source_instruments: Path,
    output_file: Path,
    allowed_symbols: set[str],
) -> dict[str, int]:
    kept_symbols: set[str] = set()
    kept_lines: list[str] = []
    source_symbols: set[str] = set()

    with source_instruments.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.rstrip("\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < 3:
                raise ValueError(f"invalid instruments line: {line!r}")
            qlib_symbol = parts[0].strip().upper()
            source_symbols.add(qlib_symbol)
            if qlib_symbol not in allowed_symbols:
                continue
            kept_symbols.add(qlib_symbol)
            kept_lines.append(line)

    if not kept_lines:
        raise ValueError("filtered instruments list is empty")

    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text("\n".join(kept_lines) + "\n", encoding="utf-8")

    missing_from_source = allowed_symbols - source_symbols
    return {
        "kept_symbols": len(kept_symbols),
        "kept_lines": len(kept_lines),
        "missing_from_source": len(missing_from_source),
    }


def main() -> None:
    args = parse_args()
    stock_info_csv = Path(args.stock_info_csv).resolve()
    source_instruments = Path(args.source_instruments).resolve()
    output_dir = Path(args.output_dir).resolve() if args.output_dir else source_instruments.resolve().parent
    output_file = output_dir / f"{args.output_market.lower()}.txt"

    allowed_symbols, load_stats = load_allowed_symbols(stock_info_csv)
    write_stats = filter_instruments_file(source_instruments, output_file, allowed_symbols)

    print(f"Stock info CSV: {stock_info_csv}")
    print(f"Source instruments: {source_instruments}")
    print(f"Output market: {args.output_market}")
    print(f"Output file: {output_file}")
    print(f"CSV rows: {load_stats['csv_rows']}")
    print(f"Excluded by board/prefix rule: {load_stats['excluded_prefix']}")
    print(f"Excluded by ST rule: {load_stats['excluded_st']}")
    print(f"Eligible symbols from CSV: {load_stats['eligible_symbols']}")
    print(f"Symbols written: {write_stats['kept_symbols']}")
    print(f"Instrument lines written: {write_stats['kept_lines']}")
    print(f"Eligible symbols missing from source instruments: {write_stats['missing_from_source']}")


if __name__ == "__main__":
    main()
