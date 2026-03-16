#!/usr/bin/env python3

from __future__ import annotations

import argparse
import copy
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd
import qlib
from qlib.cli.run import render_template, sys_config
from qlib.config import C
from qlib.contrib.report import analysis_model, analysis_position
from qlib.data import D
from qlib.model.trainer import _exe_task, _log_task_info
from qlib.utils import init_instance_by_config
from qlib.utils.data import update_config
from qlib.workflow import R
from ruamel.yaml import YAML


DEFAULT_EXPERIMENT_NAME = "workflow"
MLRUNS_DIRNAME = "mlruns"
REPORT_PATTERN = re.compile(r"^portfolio_analysis/report_normal_(.+)\.pkl$")
ANALYSIS_PATTERN = re.compile(r"^portfolio_analysis/port_analysis_(.+)\.pkl$")
RISK_FILENAMES = [
    "risk_analysis_overview.html",
    "risk_analysis_annualized_return.html",
    "risk_analysis_max_drawdown.html",
    "risk_analysis_information_ratio.html",
    "risk_analysis_std.html",
]
MODEL_PERFORMANCE_FILENAMES = [
    "model_performance_cumulative_return.html",
    "model_performance_group_distribution.html",
    "model_performance_pred_ic.html",
    "model_performance_monthly_ic.html",
    "model_performance_ic_distribution.html",
    "model_performance_autocorrelation.html",
]
STOCK_POOL_ARTIFACT_DIR = "stock_pool"
STOCK_POOL_ARTIFACT_NAME = "used_instruments.txt"
STOCK_POOL_SAMPLE_SIZE = 10


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a qlib workflow and export analysis visualizations.")
    parser.add_argument("--config", required=True, help="Workflow YAML config path.")
    parser.add_argument("--output-root", required=True, help="Directory for exported HTML reports.")
    parser.add_argument("--artifact-path", required=True, help="Artifact subdirectory to log generated HTML into.")
    return parser.parse_args()


def load_yaml(path: Path) -> dict:
    yaml = YAML(typ="safe", pure=True)
    with path.open("r", encoding="utf-8") as handle:
        return yaml.load(handle)


def resolve_base_config_path(base_config_path: str | Path, config_path: Path) -> Path:
    candidate = Path(base_config_path)
    if candidate.exists():
        return candidate

    relative_path = config_path.resolve().parent / candidate
    if relative_path.exists():
        return relative_path

    raise FileNotFoundError(f"Can't find the BASE_CONFIG file: {base_config_path}")


def load_workflow_config(config_path: Path) -> dict:
    rendered_yaml = render_template(str(config_path))
    yaml = YAML(typ="safe", pure=True)
    config = yaml.load(rendered_yaml)

    base_config_path = config.get("BASE_CONFIG_PATH")
    if base_config_path:
        base_config = load_yaml(resolve_base_config_path(base_config_path, config_path))
        config = update_config(base_config, config)

    sys_config(config, str(config_path))
    return config


def init_qlib(config: dict) -> None:
    qlib_init_config = config.get("qlib_init", {})
    if "exp_manager" in qlib_init_config:
        qlib.init(**qlib_init_config)
        return

    exp_manager = copy.deepcopy(C["exp_manager"])
    exp_manager["kwargs"]["uri"] = "file:" + str((Path.cwd() / MLRUNS_DIRNAME).resolve())
    qlib.init(**qlib_init_config, exp_manager=exp_manager)


def select_analysis_freq(artifact_paths: Sequence[str]) -> str:
    report_freqs = set()
    analysis_freqs = set()

    for artifact_path in artifact_paths:
        report_match = REPORT_PATTERN.match(artifact_path)
        if report_match:
            report_freqs.add(report_match.group(1))
            continue

        analysis_match = ANALYSIS_PATTERN.match(artifact_path)
        if analysis_match:
            analysis_freqs.add(analysis_match.group(1))

    paired_freqs = sorted(report_freqs & analysis_freqs)
    if not paired_freqs:
        raise RuntimeError(
            "No matching portfolio analysis artifacts found. "
            "Expected both report_normal_<freq>.pkl and port_analysis_<freq>.pkl."
        )

    if "1day" in paired_freqs:
        return "1day"
    return paired_freqs[0]


def export_figures(
    figures: Iterable,
    output_dir: Path,
    filenames: Sequence[str],
    fallback_prefix: str,
) -> list[Path]:
    written_paths: list[Path] = []
    for index, figure in enumerate(figures):
        if index < len(filenames):
            filename = filenames[index]
        else:
            filename = f"{fallback_prefix}_{index + 1:02d}.html"
        output_path = output_dir / filename
        figure.write_html(str(output_path))
        written_paths.append(output_path)
    return written_paths


def build_pred_label(config: dict, recorder) -> pd.DataFrame:
    dataset = init_instance_by_config(config["task"]["dataset"])
    label_df = dataset.prepare("test", col_set="label")
    if not hasattr(label_df, "columns") or len(label_df.columns) != 1:
        raise RuntimeError(f"Expected a single label column, got columns={getattr(label_df, 'columns', None)}.")
    label_df = label_df.copy()
    label_df.columns = ["label"]

    pred_df = recorder.load_object("pred.pkl")
    pred_label = pd.concat([label_df, pred_df], axis=1, sort=True).reindex(label_df.index)
    if "score" not in pred_label.columns:
        raise RuntimeError(f"Expected pred.pkl to contain a 'score' column, got columns={pred_label.columns.tolist()}.")
    return pred_label


def get_handler_kwargs(config: dict) -> dict[str, Any]:
    return config["task"]["dataset"]["kwargs"]["handler"]["kwargs"]


def resolve_provider_uri(config: dict) -> Path:
    provider_uri = config.get("qlib_init", {}).get("provider_uri")
    if provider_uri is None:
        raise RuntimeError("qlib_init.provider_uri is required to resolve the stock pool file")

    provider_path = Path(str(provider_uri)).expanduser()
    if provider_path.is_absolute():
        return provider_path.resolve()
    return (Path.cwd() / provider_path).resolve()


def dedupe_symbols(symbols: Sequence[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for symbol in symbols:
        normalized = str(symbol).strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    return deduped


def read_market_symbols(provider_uri: Path, market: str) -> list[str]:
    instruments_path = provider_uri / "instruments" / f"{market.lower()}.txt"
    if not instruments_path.exists():
        raise FileNotFoundError(f"Can't find instruments file for market={market}: {instruments_path}")

    symbols: list[str] = []
    with instruments_path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            symbols.append(line.split("\t", 1)[0])
    return dedupe_symbols(symbols)


def get_used_stock_pool(config: dict) -> tuple[str, list[str]]:
    handler_kwargs = get_handler_kwargs(config)
    instruments = handler_kwargs.get("instruments")

    if isinstance(instruments, str):
        return instruments, read_market_symbols(resolve_provider_uri(config), instruments)

    if isinstance(instruments, dict):
        market = instruments.get("market")
        if not market:
            raise RuntimeError("Instrument config dict must include a non-empty 'market'")
        if instruments.get("filter_pipe"):
            symbols = D.list_instruments(
                instruments=instruments,
                start_time=handler_kwargs.get("start_time"),
                end_time=handler_kwargs.get("end_time"),
                as_list=True,
            )
            return market, dedupe_symbols(symbols)
        return market, read_market_symbols(resolve_provider_uri(config), market)

    if isinstance(instruments, (list, tuple)):
        return "inline_list", dedupe_symbols([str(symbol) for symbol in instruments])

    raise RuntimeError(f"Unsupported instruments config type: {type(instruments)!r}")


def log_stock_pool_summary(recorder, config: dict) -> tuple[str, list[str]]:
    market, symbols = get_used_stock_pool(config)
    if not symbols:
        raise RuntimeError("Resolved stock pool is empty")

    recorder.log_params(stock_pool_market=market, stock_pool_count=len(symbols))

    with tempfile.TemporaryDirectory() as temp_dir:
        artifact_path = Path(temp_dir) / STOCK_POOL_ARTIFACT_NAME
        artifact_path.write_text("\n".join(symbols) + "\n", encoding="utf-8")
        recorder.log_artifact(str(artifact_path), artifact_path=STOCK_POOL_ARTIFACT_DIR)

    return market, symbols


def run_task_workflow(task_config: dict, experiment_name: str):
    with R.start(experiment_name=experiment_name):
        recorder = R.get_recorder()
        if getattr(recorder, "async_log", None) is not None:
            recorder.async_log.wait()
            recorder.async_log = None

        _log_task_info(task_config)
        _exe_task(task_config)
        return recorder


def main() -> None:
    args = parse_args()
    config_path = Path(args.config).resolve()
    output_root = Path(args.output_root).resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    config = load_workflow_config(config_path)
    init_qlib(config)

    experiment_name = config.get("experiment_name", DEFAULT_EXPERIMENT_NAME)
    recorder = run_task_workflow(config.get("task"), experiment_name=experiment_name)
    recorder.save_objects(config=config)
    stock_pool_market, stock_pool_symbols = log_stock_pool_summary(recorder, config)

    artifact_paths = recorder.list_artifacts("portfolio_analysis")
    if not artifact_paths:
        raise RuntimeError("No portfolio_analysis artifacts were generated by this workflow run.")

    analysis_freq = select_analysis_freq(artifact_paths)
    report_df = recorder.load_object(f"portfolio_analysis/report_normal_{analysis_freq}.pkl")
    analysis_df = recorder.load_object(f"portfolio_analysis/port_analysis_{analysis_freq}.pkl")

    report_figures = analysis_position.report_graph(report_df, show_notebook=False) or []
    if not report_figures:
        raise RuntimeError(f"report_graph produced no figures for freq={analysis_freq}.")

    risk_figures = analysis_position.risk_analysis_graph(
        analysis_df=analysis_df,
        report_normal_df=report_df,
        show_notebook=False,
    ) or []
    pred_label = build_pred_label(config, recorder)
    model_performance_figures = analysis_model.model_performance_graph(
        pred_label,
        show_notebook=False,
    ) or []

    output_dir = output_root / recorder.id
    output_dir.mkdir(parents=True, exist_ok=True)

    written_paths = export_figures(
        report_figures,
        output_dir=output_dir,
        filenames=["report_graph.html"],
        fallback_prefix="report_graph",
    )
    written_paths.extend(
        export_figures(
            risk_figures,
            output_dir=output_dir,
            filenames=RISK_FILENAMES,
            fallback_prefix="risk_analysis",
        )
    )
    written_paths.extend(
        export_figures(
            model_performance_figures,
            output_dir=output_dir,
            filenames=MODEL_PERFORMANCE_FILENAMES,
            fallback_prefix="model_performance",
        )
    )

    for output_path in written_paths:
        recorder.log_artifact(str(output_path), artifact_path=args.artifact_path)

    print(f"Recorder ID: {recorder.id}")
    print(f"Visualization output: {output_dir}")
    print(f"Stock pool market: {stock_pool_market}")
    print(f"Stock pool size: {len(stock_pool_symbols)}")
    print(f"Stock pool sample: {', '.join(stock_pool_symbols[:STOCK_POOL_SAMPLE_SIZE])}")
    print(f"Stock pool artifact: {STOCK_POOL_ARTIFACT_DIR}/{STOCK_POOL_ARTIFACT_NAME}")
    for output_path in written_paths:
        print(f"Saved: {output_path.name}")


if __name__ == "__main__":
    main()
