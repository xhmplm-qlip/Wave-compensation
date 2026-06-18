# -*- coding: utf-8 -*-
"""批量分析延时干涉拍频信号，并生成扫频补偿波形。"""

from __future__ import annotations

import argparse
import csv
import math
import os
import re
import sys
import warnings
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

# Matplotlib 默认会尝试写入用户目录；这里固定到项目内缓存目录，避免权限警告。
os.environ.setdefault("MPLCONFIGDIR", str(Path.cwd() / ".matplotlib-cache"))

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from scipy import signal
    from scipy.integrate import cumulative_trapezoid
    from scipy.interpolate import PchipInterpolator
    from scipy.ndimage import gaussian_filter
except ModuleNotFoundError as exc:
    missing_name = exc.name or "unknown"
    print(
        f"缺少 Python 依赖：{missing_name}\n"
        "请先运行：python -m pip install -r requirements.txt",
        file=sys.stderr,
    )
    raise


def configure_matplotlib_fonts() -> None:
    """优先使用 Windows 中文字体，保证图像标题中的中文可读。"""
    candidate_fonts = [
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
        Path(r"C:\Windows\Fonts\simsun.ttc"),
    ]
    for font_path in candidate_fonts:
        if font_path.exists():
            font_manager.fontManager.addfont(str(font_path))
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "SimSun", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


configure_matplotlib_fonts()


# =========================
# 关键实验参数集中配置区域
# =========================

SPEED_OF_LIGHT_M_PER_S = 299_792_458.0


@dataclass
class AnalysisConfig:
    # 光学和调制参数
    center_wavelength_nm: float = 1550.0
    delta_L_m: float = 0.2
    group_index: float = 1.468
    mod_freq_Hz: float = 1e6
    high_level_V: float = 1.90
    low_level_V: float = 0.730
    symmetry: float = 0.5
    target_bandwidth_nm: float = 0.4
    target_beat_from_bandwidth: bool = False
    compensation_iteration: int | None = None
    measured_bandwidth_nm: float | None = None
    awg_high_level_V: float | None = None
    awg_low_level_V: float | None = None
    awg_vpp_V: float | None = None
    awg_offset_V: float | None = None
    experiment_note: str = ""

    # 分析窗口参数。cycle_reference_s=0 表示默认以 t=0 作为一个周期起点。
    analysis_mode: str = "up"
    cycle_index: int = 0
    cycle_reference_s: float = 0.0
    auto_cycle_reference_from_data: bool = False
    guard_time_s: float | None = None
    guard_fraction: float = 0.10
    window_mode: str = "auto"
    window_select: str = "fixed"
    manual_window_start_s: float | None = None
    manual_window_end_s: float | None = None

    # CSV 读取参数。不确定格式时可通过命令行覆盖。
    delimiter: str = "auto"
    has_header: str = "auto"
    time_column: str = "0"
    voltage_column: str = "1"
    time_unit_scale: float = 1.0

    # 信号处理参数
    bandpass_low_Hz: float = 30e6
    bandpass_high_Hz: float = 1.2e9
    bandpass_order: int = 4
    beat_smooth_window_s: float | None = None
    beat_smooth_fraction: float = 0.06
    beat_smooth_polyorder: int = 3

    # STFT 时频参考图参数
    stft_window_s: float | None = None
    stft_window_fraction: float = 0.40
    stft_nperseg: int | None = None
    stft_noverlap: int | None = None
    stft_overlap_fraction: float = 0.95
    stft_nfft: int = 16384
    stft_window: str = "blackmanharris"
    stft_dynamic_range_dB: float = 38.0
    stft_vmax_percentile: float = 99.8
    stft_colormap: str = "turbo"
    stft_power_smooth_freq_bins: float = 0.8
    stft_power_smooth_time_bins: float = 0.6
    stft_ridge_smooth_bins: int = 9
    raw_stft_plot_max_Hz: float = 1.2e9
    comparison_stft_nperseg: int = 1024
    comparison_stft_noverlap: int = 1016
    comparison_stft_nfft: int = 32768
    comparison_stft_dynamic_range_dB: float = 32.0
    comparison_stft_vmax_percentile: float = 99.5
    comparison_stft_colormap: str = "turbo"

    # 补偿输出参数
    target_beat_freq_Hz: float | None = None
    num_awg_points: int = 16_384
    export_format: str = "csv"
    dataset_name: str = ""
    dataset_frequency_source: str = ""

    # 汇总和作图参数
    summary_grid_points: int = 2000
    figure_dpi: int = 180
    max_files: int | None = None
    skip_figures: bool = False

    warnings: list[str] = field(default_factory=list)


@dataclass
class SamplingInfo:
    sample_count: int
    time_start_s: float
    time_end_s: float
    duration_s: float
    median_dt_s: float
    sample_rate_Hz: float
    time_monotonic: bool


@dataclass
class CsvInspection:
    file_name: str
    row_count: int
    column_count: int
    non_numeric_rows: int
    time_start_s: float
    time_end_s: float
    duration_s: float
    median_dt_s: float
    sample_rate_Hz: float
    voltage_min_V: float
    voltage_max_V: float
    voltage_mean_V: float
    time_monotonic: bool


@dataclass
class InputDataset:
    name: str
    input_dir: Path
    output_dir: Path
    mod_freq_Hz: float
    source_note: str


@dataclass
class WindowSelectionRecord:
    file_name: str
    mode: str
    window_select: str
    candidate_index: int
    half_start_s: float
    half_end_s: float
    selected_start_s: float
    selected_end_s: float
    guard_time_s: float
    beat_mean_Hz: float
    beat_median_Hz: float
    beat_std_Hz: float
    beat_range_Hz: float
    amplitude_rms_V: float
    valid_points: int
    invalid_ratio: float
    selected: bool = False
    selection_score: float = np.nan
    failure_reason: str = ""


@dataclass
class HalfCycleResult:
    file_name: str
    mode: str
    raw_time_s: np.ndarray
    raw_voltage_V: np.ndarray
    filtered_voltage_V: np.ndarray
    time_s: np.ndarray
    time_abs_s: np.ndarray
    time_in_half_s: np.ndarray
    raw_selected_voltage_V: np.ndarray
    filtered_selected_voltage_V: np.ndarray
    beat_freq_Hz: np.ndarray
    beat_freq_smooth_Hz: np.ndarray
    stft_time_s: np.ndarray
    stft_freq_Hz: np.ndarray
    stft_power: np.ndarray
    stft_ridge_Hz: np.ndarray
    stft_ridge_interp_Hz: np.ndarray
    dnu_dt_Hz_per_s: np.ndarray
    delta_nu_Hz: np.ndarray
    wavelength_nm: np.ndarray
    delta_lambda_nm: np.ndarray
    drive_voltage_V: np.ndarray
    sampling: SamplingInfo
    valid_start_s: float
    valid_end_s: float
    half_start_s: float
    half_end_s: float
    window_selection_records: list[WindowSelectionRecord] = field(default_factory=list)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="批量分析延时干涉拍频 CSV，并生成光源扫频补偿波形。"
    )
    parser.add_argument("--input", default="data_raw", help="输入 CSV 文件夹")
    parser.add_argument("--output", default="output", help="输出文件夹")
    parser.add_argument("--mode", choices=["up", "down", "full"], default="up")
    parser.add_argument("--mod-freq", type=float, default=1e6, help="调制频率，单位 Hz")
    parser.add_argument("--high-level", type=float, default=AnalysisConfig.high_level_V, help="补偿电压归一化对应的高电平，单位 V")
    parser.add_argument("--low-level", type=float, default=AnalysisConfig.low_level_V, help="补偿电压归一化对应的低电平，单位 V")
    parser.add_argument("--target-bandwidth-nm", type=float, default=AnalysisConfig.target_bandwidth_nm, help="目标光谱带宽，单位 nm，默认记录为 0.4 nm")
    parser.add_argument("--target-beat-from-bandwidth", action="store_true", help="根据目标光谱带宽反算目标拍频；默认仅记录目标带宽")
    parser.add_argument("--compensation-iteration", type=int, default=None, help="补偿次数记录：0=原始，1=一次补偿，2=二次补偿")
    parser.add_argument("--measured-bandwidth-nm", type=float, default=None, help="本次实验实测光谱带宽，单位 nm")
    parser.add_argument("--awg-high-level", type=float, default=None, help="EasyWave/信号源实际设置高电平，单位 V")
    parser.add_argument("--awg-low-level", type=float, default=None, help="EasyWave/信号源实际设置低电平，单位 V")
    parser.add_argument("--awg-vpp", type=float, default=None, help="EasyWave/信号源实际设置 Vpp，单位 V")
    parser.add_argument("--awg-offset", type=float, default=None, help="EasyWave/信号源实际设置 offset，单位 V")
    parser.add_argument("--experiment-note", default="", help="实验记录备注")
    parser.add_argument("--cycle-index", type=int, default=0)
    parser.add_argument("--cycle-reference-s", type=float, default=0.0)
    parser.add_argument(
        "--cycle-reference-from-data",
        action="store_true",
        help="根据每个 CSV 的采集时间范围自动放置一个完整调制周期，适合示波器触发相位与 t=0 不一致的数据",
    )
    parser.add_argument("--guard-time-s", type=float, default=None, help="兼容旧用法：显式指定保护时间，默认按 --guard-fraction 自动计算")
    parser.add_argument("--guard-fraction", type=float, default=0.10, help="保护区占半周期比例，默认 0.10")
    parser.add_argument("--window-mode", choices=["theoretical", "auto", "manual"], default="auto")
    parser.add_argument("--window-select", choices=["fixed", "highbeat", "lowbeat", "stable"], default="fixed")
    parser.add_argument("--manual-window-start-s", type=float, default=None)
    parser.add_argument("--manual-window-end-s", type=float, default=None)
    parser.add_argument("--target-beat-freq", type=float, default=None)
    parser.add_argument("--num-awg-points", type=int, default=16_384)
    parser.add_argument("--bandpass-low", type=float, default=AnalysisConfig.bandpass_low_Hz)
    parser.add_argument("--bandpass-high", type=float, default=AnalysisConfig.bandpass_high_Hz)
    parser.add_argument("--beat-smooth-window-s", type=float, default=None, help="兼容旧用法：显式指定 Hilbert 平滑窗口时间")
    parser.add_argument("--beat-smooth-fraction", type=float, default=0.06, help="Hilbert 平滑窗口占半周期比例，默认 0.06")
    parser.add_argument("--stft-window-s", type=float, default=None, help="显式指定 STFT 窗口时间，优先级高于 --stft-window-fraction")
    parser.add_argument("--stft-window-fraction", type=float, default=0.40, help="STFT 窗口占半周期比例，默认 0.40")
    parser.add_argument("--stft-nperseg", type=int, default=None, help="兼容旧用法：显式指定 STFT 窗口点数")
    parser.add_argument("--stft-noverlap", type=int, default=None)
    parser.add_argument("--stft-overlap-fraction", type=float, default=0.95, help="自动 STFT 重叠比例，越大时间方向越细密，默认 0.95")
    parser.add_argument("--stft-nfft", type=int, default=16_384)
    parser.add_argument("--stft-dynamic-range-db", type=float, default=38.0, help="STFT 颜色动态范围，数值越小主频越突出")
    parser.add_argument("--stft-vmax-percentile", type=float, default=99.8, help="STFT 颜色上限百分位，默认 99.8")
    parser.add_argument("--stft-colormap", default="turbo", help="STFT 色图，默认 turbo")
    parser.add_argument("--stft-ridge-smooth-bins", type=int, default=9)
    parser.add_argument("--raw-stft-plot-max", type=float, default=AnalysisConfig.raw_stft_plot_max_Hz)
    parser.add_argument("--comparison-stft-nperseg", type=int, default=AnalysisConfig.comparison_stft_nperseg, help="三组对比图专用 STFT 窗长点数，默认 1024")
    parser.add_argument("--comparison-stft-noverlap", type=int, default=AnalysisConfig.comparison_stft_noverlap, help="三组对比图专用 STFT 重叠点数，默认 1016")
    parser.add_argument("--comparison-stft-nfft", type=int, default=AnalysisConfig.comparison_stft_nfft, help="三组对比图专用 STFT NFFT，默认 32768")
    parser.add_argument("--comparison-stft-dynamic-range-db", type=float, default=AnalysisConfig.comparison_stft_dynamic_range_dB, help="三组对比图专用颜色动态范围，默认 32 dB")
    parser.add_argument("--comparison-stft-vmax-percentile", type=float, default=AnalysisConfig.comparison_stft_vmax_percentile, help="三组对比图专用颜色上限百分位，默认 99.5")
    parser.add_argument("--comparison-stft-colormap", default=AnalysisConfig.comparison_stft_colormap, help="三组对比图专用 STFT 色图")
    parser.add_argument("--time-column", default="0")
    parser.add_argument("--voltage-column", default="1")
    parser.add_argument("--delimiter", default="auto")
    parser.add_argument("--has-header", choices=["auto", "true", "false"], default="auto")
    parser.add_argument("--max-files", type=int, default=None, help="仅处理前 N 个 CSV，便于试运行")
    parser.add_argument("--skip-figures", action="store_true", help="跳过图像输出")
    return parser.parse_args()


def infer_compensation_iteration_from_name(name: str) -> int:
    normalized_name = name.lower().replace(" ", "")
    if "0604pm" in normalized_name:
        return 3
    if "comx3" in normalized_name or "com3" in normalized_name or "iter3" in normalized_name:
        return 3
    if (
        "comx2" in normalized_name
        or "com2" in normalized_name
        or "iter2" in normalized_name
    ):
        return 2
    if "com" in normalized_name or "iter1" in normalized_name:
        return 1
    return 0


def resolve_awg_level_parameters(config: AnalysisConfig) -> None:
    # EasyWave 导入的是归一化波形；这里单独记录信号源实际线性缩放和平移参数。
    high = config.awg_high_level_V
    low = config.awg_low_level_V
    vpp = config.awg_vpp_V
    offset = config.awg_offset_V

    if high is not None and low is not None:
        if high <= low:
            raise ValueError("--awg-high-level 必须大于 --awg-low-level")
        if vpp is None:
            config.awg_vpp_V = high - low
        if offset is None:
            config.awg_offset_V = 0.5 * (high + low)
        return

    if vpp is not None:
        if vpp <= 0:
            raise ValueError("--awg-vpp 必须为正数")
        if offset is not None:
            config.awg_high_level_V = offset + 0.5 * vpp
            config.awg_low_level_V = offset - 0.5 * vpp


def build_config(args: argparse.Namespace) -> AnalysisConfig:
    config = AnalysisConfig()
    config.analysis_mode = args.mode
    config.mod_freq_Hz = args.mod_freq
    config.high_level_V = args.high_level
    config.low_level_V = args.low_level
    if config.high_level_V <= config.low_level_V:
        raise ValueError("--high-level 必须大于 --low-level")
    config.target_bandwidth_nm = args.target_bandwidth_nm
    if config.target_bandwidth_nm <= 0:
        raise ValueError("--target-bandwidth-nm 必须为正数")
    config.target_beat_from_bandwidth = args.target_beat_from_bandwidth
    config.compensation_iteration = args.compensation_iteration
    if config.compensation_iteration is not None and config.compensation_iteration < 0:
        raise ValueError("--compensation-iteration 不能为负数")
    config.measured_bandwidth_nm = args.measured_bandwidth_nm
    config.awg_high_level_V = args.awg_high_level
    config.awg_low_level_V = args.awg_low_level
    config.awg_vpp_V = args.awg_vpp
    config.awg_offset_V = args.awg_offset
    config.experiment_note = args.experiment_note
    resolve_awg_level_parameters(config)
    config.cycle_index = args.cycle_index
    config.cycle_reference_s = args.cycle_reference_s
    config.auto_cycle_reference_from_data = args.cycle_reference_from_data
    config.guard_time_s = args.guard_time_s
    config.guard_fraction = args.guard_fraction
    config.window_mode = args.window_mode
    config.window_select = args.window_select
    if args.window_mode == "auto" and args.window_select == "fixed":
        config.window_select = "stable"
    if args.window_mode == "theoretical" and config.window_select != "fixed":
        config.window_mode = "auto"
    config.manual_window_start_s = args.manual_window_start_s
    config.manual_window_end_s = args.manual_window_end_s
    config.target_beat_freq_Hz = args.target_beat_freq
    config.num_awg_points = args.num_awg_points
    config.bandpass_low_Hz = args.bandpass_low
    config.bandpass_high_Hz = args.bandpass_high
    config.beat_smooth_window_s = args.beat_smooth_window_s
    config.beat_smooth_fraction = args.beat_smooth_fraction
    config.stft_window_s = args.stft_window_s
    config.stft_window_fraction = args.stft_window_fraction
    config.stft_nperseg = args.stft_nperseg
    config.stft_noverlap = args.stft_noverlap
    config.stft_overlap_fraction = args.stft_overlap_fraction
    config.stft_nfft = args.stft_nfft
    config.stft_dynamic_range_dB = args.stft_dynamic_range_db
    config.stft_vmax_percentile = args.stft_vmax_percentile
    config.stft_colormap = args.stft_colormap
    config.stft_ridge_smooth_bins = args.stft_ridge_smooth_bins
    config.raw_stft_plot_max_Hz = args.raw_stft_plot_max
    config.comparison_stft_nperseg = args.comparison_stft_nperseg
    config.comparison_stft_noverlap = args.comparison_stft_noverlap
    config.comparison_stft_nfft = args.comparison_stft_nfft
    config.comparison_stft_dynamic_range_dB = args.comparison_stft_dynamic_range_db
    config.comparison_stft_vmax_percentile = args.comparison_stft_vmax_percentile
    config.comparison_stft_colormap = args.comparison_stft_colormap
    if config.comparison_stft_nperseg <= 4:
        raise ValueError("--comparison-stft-nperseg 必须大于 4")
    if config.comparison_stft_noverlap < 0 or config.comparison_stft_noverlap >= config.comparison_stft_nperseg:
        raise ValueError("--comparison-stft-noverlap 必须小于 --comparison-stft-nperseg")
    config.time_column = args.time_column
    config.voltage_column = args.voltage_column
    config.delimiter = args.delimiter
    config.has_header = args.has_header
    config.max_files = args.max_files
    config.skip_figures = args.skip_figures
    return config


def ensure_output_dirs(output_dir: Path) -> dict[str, Path]:
    dirs = {
        "root": output_dir,
        "figures_single": output_dir / "figures_single",
        "figures_summary": output_dir / "figures_summary",
        "data_single": output_dir / "data_single",
        "data_summary": output_dir / "data_summary",
        "compensation": output_dir / "compensation",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


def parse_column_key(column_key: str, columns: Iterable[object]) -> object:
    if column_key.lstrip("-").isdigit():
        index = int(column_key)
        columns_list = list(columns)
        if index < 0 or index >= len(columns_list):
            raise ValueError(f"列索引 {index} 超出 CSV 列范围")
        return columns_list[index]
    return column_key


def sniff_delimiter(path: Path, configured_delimiter: str) -> str:
    if configured_delimiter != "auto":
        return configured_delimiter
    sample = path.read_text(encoding="utf-8", errors="ignore")[:4096]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t ").delimiter
    except csv.Error:
        return ","


def first_nonempty_row(path: Path, delimiter: str) -> list[str]:
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        for row in reader:
            if row and any(cell.strip() for cell in row):
                return row
    raise ValueError(f"{path} 没有可读取的数据行")


def row_has_numeric_columns(row: list[str], time_column: str, voltage_column: str) -> bool:
    def value_at(column_key: str) -> str:
        if column_key.lstrip("-").isdigit():
            return row[int(column_key)]
        return ""

    try:
        float(value_at(time_column))
        float(value_at(voltage_column))
        return True
    except (ValueError, IndexError):
        return False


def detect_has_header(path: Path, delimiter: str, config: AnalysisConfig) -> bool:
    if config.has_header == "true":
        return True
    if config.has_header == "false":
        return False
    row = first_nonempty_row(path, delimiter)
    return not row_has_numeric_columns(row, config.time_column, config.voltage_column)


def load_waveform_csv(path: Path, config: AnalysisConfig) -> tuple[np.ndarray, np.ndarray, CsvInspection]:
    delimiter = sniff_delimiter(path, config.delimiter)
    has_header = detect_has_header(path, delimiter, config)
    header = 0 if has_header else None

    dataframe = pd.read_csv(
        path,
        sep=delimiter,
        header=header,
        engine="python",
        skip_blank_lines=True,
    )
    dataframe = dataframe.dropna(how="all")
    time_key = parse_column_key(config.time_column, dataframe.columns)
    voltage_key = parse_column_key(config.voltage_column, dataframe.columns)

    time_series = pd.to_numeric(dataframe[time_key], errors="coerce") * config.time_unit_scale
    voltage_series = pd.to_numeric(dataframe[voltage_key], errors="coerce")
    valid_mask = np.isfinite(time_series.to_numpy()) & np.isfinite(voltage_series.to_numpy())
    non_numeric_rows = int((~valid_mask).sum())

    time_s = time_series.to_numpy(dtype=float)[valid_mask]
    voltage_V = voltage_series.to_numpy(dtype=float)[valid_mask]
    if time_s.size < 4:
        raise ValueError(f"{path.name} 有效数据点过少，无法分析")

    sort_index = np.argsort(time_s)
    time_s = time_s[sort_index]
    voltage_V = voltage_V[sort_index]

    sampling = estimate_sampling_info(time_s)
    inspection = CsvInspection(
        file_name=path.name,
        row_count=int(time_s.size),
        column_count=int(dataframe.shape[1]),
        non_numeric_rows=non_numeric_rows,
        time_start_s=float(time_s[0]),
        time_end_s=float(time_s[-1]),
        duration_s=float(time_s[-1] - time_s[0]),
        median_dt_s=float(sampling.median_dt_s),
        sample_rate_Hz=float(sampling.sample_rate_Hz),
        voltage_min_V=float(np.min(voltage_V)),
        voltage_max_V=float(np.max(voltage_V)),
        voltage_mean_V=float(np.mean(voltage_V)),
        time_monotonic=bool(sampling.time_monotonic),
    )
    return time_s, voltage_V, inspection


def estimate_sampling_info(time_s: np.ndarray) -> SamplingInfo:
    dt_s = np.diff(time_s)
    median_dt_s = float(np.median(dt_s))
    if median_dt_s <= 0:
        raise ValueError("时间列不是递增序列，无法估算采样率")
    return SamplingInfo(
        sample_count=int(time_s.size),
        time_start_s=float(time_s[0]),
        time_end_s=float(time_s[-1]),
        duration_s=float(time_s[-1] - time_s[0]),
        median_dt_s=median_dt_s,
        sample_rate_Hz=float(1.0 / median_dt_s),
        time_monotonic=bool(np.all(dt_s > 0)),
    )


def inspect_csv_files(files: list[Path], config: AnalysisConfig, output_dirs: dict[str, Path]) -> list[CsvInspection]:
    inspections: list[CsvInspection] = []
    for path in files:
        try:
            time_s, voltage_V, inspection = load_waveform_csv(path, config)
        except Exception as exc:
            add_warning_once(config, f"{path.name} 输入检查失败：{exc}")
            continue
        _ = time_s, voltage_V
        inspections.append(inspection)
    inspection_columns = list(CsvInspection.__annotations__.keys())
    dataframe = pd.DataFrame([inspection.__dict__ for inspection in inspections], columns=inspection_columns)
    dataframe.to_csv(output_dirs["data_summary"] / "input_inspection.csv", index=False, encoding="utf-8-sig")
    return inspections


def save_window_selection_records(
    records: list[WindowSelectionRecord], output_dirs: dict[str, Path]
) -> Path:
    path = output_dirs["data_summary"] / "window_selection.csv"
    columns = list(WindowSelectionRecord.__annotations__.keys())
    dataframe = pd.DataFrame([record.__dict__ for record in records], columns=columns)
    dataframe.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def success_quality_record(path: Path, mode: str, result: HalfCycleResult) -> dict[str, object]:
    selected_records = [record for record in result.window_selection_records if record.selected]
    selected_record = selected_records[0] if selected_records else None
    return {
        "file_name": path.name,
        "mode": mode,
        "status": "success",
        "failure_reason": "",
        "sample_count": result.sampling.sample_count,
        "sample_rate_Hz": result.sampling.sample_rate_Hz,
        "time_start_s": result.sampling.time_start_s,
        "time_end_s": result.sampling.time_end_s,
        "selected_start_s": result.valid_start_s,
        "selected_end_s": result.valid_end_s,
        "half_start_s": result.half_start_s,
        "half_end_s": result.half_end_s,
        "selected_points": int(result.time_s.size),
        "beat_median_Hz": float(np.nanmedian(result.beat_freq_smooth_Hz)),
        "beat_std_Hz": float(np.nanstd(result.beat_freq_smooth_Hz)),
        "invalid_ratio": selected_record.invalid_ratio if selected_record is not None else np.nan,
        "window_select": selected_record.window_select if selected_record is not None else "",
    }


def failure_quality_record(path: Path, mode: str, failure_reason: str) -> dict[str, object]:
    return {
        "file_name": path.name,
        "mode": mode,
        "status": "failed",
        "failure_reason": failure_reason,
        "sample_count": np.nan,
        "sample_rate_Hz": np.nan,
        "time_start_s": np.nan,
        "time_end_s": np.nan,
        "selected_start_s": np.nan,
        "selected_end_s": np.nan,
        "half_start_s": np.nan,
        "half_end_s": np.nan,
        "selected_points": 0,
        "beat_median_Hz": np.nan,
        "beat_std_Hz": np.nan,
        "invalid_ratio": np.nan,
        "window_select": "",
    }


def save_file_quality_records(records: list[dict[str, object]], output_dirs: dict[str, Path]) -> Path:
    path = output_dirs["data_summary"] / "file_quality.csv"
    columns = [
        "file_name",
        "mode",
        "status",
        "failure_reason",
        "sample_count",
        "sample_rate_Hz",
        "time_start_s",
        "time_end_s",
        "selected_start_s",
        "selected_end_s",
        "half_start_s",
        "half_end_s",
        "selected_points",
        "beat_median_Hz",
        "beat_std_Hz",
        "invalid_ratio",
        "window_select",
    ]
    pd.DataFrame(records, columns=columns).to_csv(path, index=False, encoding="utf-8-sig")
    return path


def design_bandpass_filter(sample_rate_Hz: float, config: AnalysisConfig) -> np.ndarray:
    nyquist_Hz = 0.5 * sample_rate_Hz
    low_Hz = config.bandpass_low_Hz
    high_Hz = config.bandpass_high_Hz
    if high_Hz >= nyquist_Hz:
        high_Hz = 0.95 * nyquist_Hz
        config.warnings.append(
            f"带通上限超过奈奎斯特频率，已自动调整为 {high_Hz:.3e} Hz"
        )
    if low_Hz <= 0 or low_Hz >= high_Hz:
        raise ValueError("带通滤波频率设置不合理，请检查 bandpass_low_Hz 和 bandpass_high_Hz")
    return signal.butter(
        config.bandpass_order,
        [low_Hz / nyquist_Hz, high_Hz / nyquist_Hz],
        btype="bandpass",
        output="sos",
    )


def preprocess_signal(
    time_s: np.ndarray, voltage_V: np.ndarray, config: AnalysisConfig
) -> tuple[np.ndarray, np.ndarray, SamplingInfo]:
    sampling = estimate_sampling_info(time_s)
    voltage_ac_V = voltage_V - np.mean(voltage_V)
    sos = design_bandpass_filter(sampling.sample_rate_Hz, config)
    filtered_voltage_V = signal.sosfiltfilt(sos, voltage_ac_V)
    return voltage_ac_V, filtered_voltage_V, sampling


def add_warning_once(config: AnalysisConfig, message: str) -> None:
    if message not in config.warnings:
        config.warnings.append(message)


def get_period_s(config: AnalysisConfig) -> float:
    if config.mod_freq_Hz <= 0:
        raise ValueError("mod_freq_Hz 必须大于 0")
    return 1.0 / config.mod_freq_Hz


def get_nominal_half_cycle_duration_s(config: AnalysisConfig) -> float:
    return 0.5 * get_period_s(config)


def get_effective_guard_time_s(half_duration_s: float, config: AnalysisConfig) -> float:
    if config.guard_fraction < 0:
        raise ValueError("guard_fraction 不能为负数")
    guard_time_s = (
        config.guard_time_s
        if config.guard_time_s is not None
        else config.guard_fraction * half_duration_s
    )
    max_guard_time_s = 0.45 * half_duration_s
    if guard_time_s >= max_guard_time_s:
        guard_time_s = min(config.guard_fraction * half_duration_s, max_guard_time_s)
        add_warning_once(
            config,
            (
                "guard_time_s is too large for the selected modulation frequency; "
                f"using {guard_time_s:.3e} s for this run."
            ),
        )
    return guard_time_s


def get_half_cycle_duration_s(mode: str, config: AnalysisConfig) -> float:
    if mode in {"up", "down"}:
        return get_nominal_half_cycle_duration_s(config)
    raise ValueError(f"不支持的半周期模式：{mode}")


def get_theoretical_half_cycle_span(mode: str, config: AnalysisConfig) -> tuple[float, float]:
    period_s = get_period_s(config)
    half_duration_s = get_nominal_half_cycle_duration_s(config)
    cycle_start_s = config.cycle_reference_s + config.cycle_index * period_s

    if mode == "up":
        half_start_s = cycle_start_s
        half_end_s = cycle_start_s + half_duration_s
    elif mode == "down":
        half_start_s = cycle_start_s + half_duration_s
        half_end_s = cycle_start_s + period_s
    else:
        raise ValueError(f"不支持的半周期模式：{mode}")
    return half_start_s, half_end_s


def get_half_cycle_bounds(mode: str, config: AnalysisConfig) -> tuple[float, float, float, float]:
    half_start_s, half_end_s = get_theoretical_half_cycle_span(mode, config)
    guard_time_s = get_effective_guard_time_s(half_end_s - half_start_s, config)
    valid_start_s = half_start_s + guard_time_s
    valid_end_s = half_end_s - guard_time_s
    if valid_end_s <= valid_start_s:
        raise ValueError("guard_time_s 过大，导致有效半周期窗口为空")
    return half_start_s, half_end_s, valid_start_s, valid_end_s


def infer_cycle_reference_from_data(time_s: np.ndarray, config: AnalysisConfig) -> float:
    """根据采集时间范围推断周期起点，避免示波器触发相位偏移导致没有完整半周期。"""
    time_start_s = float(time_s[0])
    time_end_s = float(time_s[-1])
    period_s = get_period_s(config)
    half_duration_s = get_nominal_half_cycle_duration_s(config)
    duration_s = time_end_s - time_start_s

    if duration_s >= period_s:
        # 将一个完整调制周期放在采集窗口中央，适合 25 ns/div、总长约 250 ns 的示波器数据。
        return 0.5 * (time_start_s + time_end_s - period_s)
    if duration_s >= half_duration_s:
        return 0.5 * (time_start_s + time_end_s - half_duration_s)
    return config.cycle_reference_s


def get_window_config_for_data(time_s: np.ndarray, config: AnalysisConfig) -> AnalysisConfig:
    if not config.auto_cycle_reference_from_data or config.window_mode == "manual":
        return config
    inferred_reference_s = infer_cycle_reference_from_data(time_s, config)
    return replace(config, cycle_reference_s=inferred_reference_s, cycle_index=0)


def make_window_selection_record(
    file_name: str,
    mode: str,
    window_select: str,
    candidate_index: int,
    half_start_s: float,
    half_end_s: float,
    valid_start_s: float,
    valid_end_s: float,
    guard_time_s: float,
    time_s: np.ndarray,
    filtered_voltage_V: np.ndarray,
    beat_freq_Hz: np.ndarray,
    config: AnalysisConfig,
) -> WindowSelectionRecord:
    mask = (time_s >= valid_start_s) & (time_s <= valid_end_s)
    point_count = int(mask.sum())
    if point_count == 0:
        return WindowSelectionRecord(
            file_name=file_name,
            mode=mode,
            window_select=window_select,
            candidate_index=candidate_index,
            half_start_s=half_start_s,
            half_end_s=half_end_s,
            selected_start_s=valid_start_s,
            selected_end_s=valid_end_s,
            guard_time_s=guard_time_s,
            beat_mean_Hz=np.nan,
            beat_median_Hz=np.nan,
            beat_std_Hz=np.nan,
            beat_range_Hz=np.nan,
            amplitude_rms_V=np.nan,
            valid_points=0,
            invalid_ratio=1.0,
            failure_reason="窗口内没有数据点",
        )

    local_beat_Hz = beat_freq_Hz[mask]
    local_voltage_V = filtered_voltage_V[mask]
    beat_valid_mask = (
        np.isfinite(local_beat_Hz)
        & (local_beat_Hz >= config.bandpass_low_Hz)
        & (local_beat_Hz <= config.bandpass_high_Hz)
    )
    valid_beat_Hz = local_beat_Hz[beat_valid_mask]
    valid_points = int(valid_beat_Hz.size)
    invalid_ratio = float(1.0 - valid_points / max(point_count, 1))
    amplitude_rms_V = float(np.sqrt(np.nanmean(local_voltage_V**2)))

    if valid_points == 0:
        beat_mean_Hz = beat_median_Hz = beat_std_Hz = beat_range_Hz = np.nan
        failure_reason = "窗口内没有有效拍频点"
    else:
        beat_mean_Hz = float(np.nanmean(valid_beat_Hz))
        beat_median_Hz = float(np.nanmedian(valid_beat_Hz))
        beat_std_Hz = float(np.nanstd(valid_beat_Hz))
        beat_range_Hz = float(np.nanmax(valid_beat_Hz) - np.nanmin(valid_beat_Hz))
        failure_reason = ""
        if valid_points < 16:
            failure_reason = "有效拍频点少于 16"

    return WindowSelectionRecord(
        file_name=file_name,
        mode=mode,
        window_select=window_select,
        candidate_index=candidate_index,
        half_start_s=half_start_s,
        half_end_s=half_end_s,
        selected_start_s=valid_start_s,
        selected_end_s=valid_end_s,
        guard_time_s=guard_time_s,
        beat_mean_Hz=beat_mean_Hz,
        beat_median_Hz=beat_median_Hz,
        beat_std_Hz=beat_std_Hz,
        beat_range_Hz=beat_range_Hz,
        amplitude_rms_V=amplitude_rms_V,
        valid_points=valid_points,
        invalid_ratio=invalid_ratio,
        failure_reason=failure_reason,
    )


def enumerate_auto_window_records(
    file_name: str,
    time_s: np.ndarray,
    filtered_voltage_V: np.ndarray,
    beat_freq_Hz: np.ndarray,
    mode: str,
    config: AnalysisConfig,
) -> list[WindowSelectionRecord]:
    half_duration_s = get_nominal_half_cycle_duration_s(config)
    period_s = get_period_s(config)
    guard_time_s = get_effective_guard_time_s(half_duration_s, config)
    # 自动窗口也要保持上升/下降半周期的相位：up 从周期起点开始，down 延后半周期。
    if mode == "up":
        mode_offset_s = 0.0
        half_index_offset = 0
    elif mode == "down":
        mode_offset_s = half_duration_s
        half_index_offset = 1
    else:
        raise ValueError(f"不支持的自动窗口模式：{mode}")
    reference_s = config.cycle_reference_s + mode_offset_s
    first_cycle_index = int(math.ceil((float(time_s[0]) - reference_s) / period_s))
    last_cycle_index = int(math.floor((float(time_s[-1]) - reference_s - half_duration_s) / period_s))

    records: list[WindowSelectionRecord] = []
    for cycle_index in range(first_cycle_index, last_cycle_index + 1):
        half_start_s = reference_s + cycle_index * period_s
        half_end_s = half_start_s + half_duration_s
        valid_start_s = half_start_s + guard_time_s
        valid_end_s = half_end_s - guard_time_s
        candidate_index = 2 * cycle_index + half_index_offset
        records.append(
            make_window_selection_record(
                file_name,
                mode,
                config.window_select,
                candidate_index,
                half_start_s,
                half_end_s,
                valid_start_s,
                valid_end_s,
                guard_time_s,
                time_s,
                filtered_voltage_V,
                beat_freq_Hz,
                config,
            )
        )
    return records


def choose_auto_window_record(
    records: list[WindowSelectionRecord], config: AnalysisConfig
) -> WindowSelectionRecord:
    if not records:
        raise ValueError("自动窗口选择失败：采集时间范围内没有完整半周期")

    eligible_records = [
        record
        for record in records
        if record.valid_points >= 16
        and record.invalid_ratio <= 0.50
        and np.isfinite(record.beat_median_Hz)
        and np.isfinite(record.beat_std_Hz)
    ]
    if not eligible_records:
        raise ValueError("自动窗口选择失败：没有满足有效点数和拍频质量要求的半周期")

    if config.window_select == "highbeat":
        selected_record = max(eligible_records, key=lambda record: record.beat_median_Hz)
        for record in records:
            record.selection_score = record.beat_median_Hz
    elif config.window_select == "lowbeat":
        selected_record = min(eligible_records, key=lambda record: record.beat_median_Hz)
        for record in records:
            record.selection_score = -record.beat_median_Hz
    elif config.window_select == "stable":
        finite_amplitudes = np.array(
            [record.amplitude_rms_V for record in eligible_records if np.isfinite(record.amplitude_rms_V)]
        )
        amplitude_threshold = 0.25 * float(np.nanmedian(finite_amplitudes)) if finite_amplitudes.size else 0.0
        stable_records = [
            record for record in eligible_records if record.amplitude_rms_V >= amplitude_threshold
        ]
        if not stable_records:
            stable_records = eligible_records
        selected_record = min(
            stable_records,
            key=lambda record: (record.beat_std_Hz, record.invalid_ratio, -record.amplitude_rms_V),
        )
        for record in records:
            record.selection_score = -record.beat_std_Hz
    else:
        raise ValueError(f"不支持的自动窗口选择方式：{config.window_select}")

    selected_record.selected = True
    return selected_record


def select_valid_window(
    file_name: str,
    time_s: np.ndarray,
    filtered_voltage_V: np.ndarray,
    beat_freq_Hz: np.ndarray,
    mode: str,
    config: AnalysisConfig,
) -> tuple[np.ndarray, float, float, float, float, list[WindowSelectionRecord]]:
    window_config = get_window_config_for_data(time_s, config)
    if config.window_mode == "manual":
        if config.manual_window_start_s is None or config.manual_window_end_s is None:
            raise ValueError("manual window mode requires --manual-window-start-s and --manual-window-end-s")
        valid_start_s = config.manual_window_start_s
        valid_end_s = config.manual_window_end_s
        if valid_end_s <= valid_start_s:
            raise ValueError("manual window end must be greater than start")
        half_duration_s = get_half_cycle_duration_s(mode, config)
        guard_time_s = min(get_effective_guard_time_s(half_duration_s, config), 0.45 * (valid_end_s - valid_start_s))
        half_start_s = valid_start_s - guard_time_s
        half_end_s = valid_end_s + guard_time_s
        selection_record = make_window_selection_record(
            file_name,
            mode,
            "manual",
            config.cycle_index,
            half_start_s,
            half_end_s,
            valid_start_s,
            valid_end_s,
            guard_time_s,
            time_s,
            filtered_voltage_V,
            beat_freq_Hz,
            config,
        )
        selection_record.selected = True
        selection_records = [selection_record]
    elif config.window_select != "fixed":
        selection_records = enumerate_auto_window_records(
            file_name,
            time_s,
            filtered_voltage_V,
            beat_freq_Hz,
            mode,
            window_config,
        )
        selected_record = choose_auto_window_record(selection_records, window_config)
        half_start_s = selected_record.half_start_s
        half_end_s = selected_record.half_end_s
        valid_start_s = selected_record.selected_start_s
        valid_end_s = selected_record.selected_end_s
    else:
        half_start_s, half_end_s, valid_start_s, valid_end_s = get_half_cycle_bounds(mode, window_config)
        guard_time_s = get_effective_guard_time_s(half_end_s - half_start_s, window_config)
        selection_record = make_window_selection_record(
            file_name,
            mode,
            "fixed",
            window_config.cycle_index,
            half_start_s,
            half_end_s,
            valid_start_s,
            valid_end_s,
            guard_time_s,
            time_s,
            filtered_voltage_V,
            beat_freq_Hz,
            window_config,
        )
        selection_record.selected = True
        selection_records = [selection_record]

    mask = (time_s >= valid_start_s) & (time_s <= valid_end_s)
    if int(mask.sum()) < 16 and config.window_mode == "theoretical":
        fallback_config = replace(window_config, window_mode="auto", window_select="stable")
        selection_records = enumerate_auto_window_records(
            file_name,
            time_s,
            filtered_voltage_V,
            beat_freq_Hz,
            mode,
            fallback_config,
        )
        selected_record = choose_auto_window_record(selection_records, fallback_config)
        half_start_s = selected_record.half_start_s
        half_end_s = selected_record.half_end_s
        valid_start_s = selected_record.selected_start_s
        valid_end_s = selected_record.selected_end_s
        mask = (time_s >= valid_start_s) & (time_s <= valid_end_s)
        add_warning_once(
            config,
            (
                f"{file_name} [{mode}] 理论窗口内点数不足，已自动改用稳定半周期窗口："
                f"{valid_start_s:.3e} 到 {valid_end_s:.3e} s"
            ),
        )
    if int(mask.sum()) < 16:
        raise ValueError(
            f"{mode} 有效窗口内数据点过少。窗口为 {valid_start_s:.3e} 到 {valid_end_s:.3e} s"
        )
    return mask, half_start_s, half_end_s, valid_start_s, valid_end_s, selection_records


def savgol_smooth(values: np.ndarray, sample_rate_Hz: float, config: AnalysisConfig) -> np.ndarray:
    if config.beat_smooth_fraction < 0:
        raise ValueError("beat_smooth_fraction 不能为负数")
    beat_smooth_window_s = (
        config.beat_smooth_window_s
        if config.beat_smooth_window_s is not None
        else config.beat_smooth_fraction * get_nominal_half_cycle_duration_s(config)
    )
    window_points = max(5, int(round(beat_smooth_window_s * sample_rate_Hz)))
    if window_points % 2 == 0:
        window_points += 1
    if window_points >= values.size:
        window_points = values.size - 1 if values.size % 2 == 0 else values.size
    if window_points <= config.beat_smooth_polyorder + 2:
        return values.copy()
    return signal.savgol_filter(values, window_points, config.beat_smooth_polyorder, mode="interp")


def extract_instantaneous_beat_hilbert(
    time_s: np.ndarray, filtered_voltage_V: np.ndarray, sampling: SamplingInfo, config: AnalysisConfig
) -> tuple[np.ndarray, np.ndarray]:
    analytic_signal = signal.hilbert(filtered_voltage_V)
    phase_rad = np.unwrap(np.angle(analytic_signal))
    beat_freq_Hz = np.gradient(phase_rad, time_s) / (2.0 * np.pi)
    beat_freq_Hz = np.abs(beat_freq_Hz)
    beat_freq_smooth_Hz = savgol_smooth(beat_freq_Hz, sampling.sample_rate_Hz, config)
    return beat_freq_Hz, beat_freq_smooth_Hz


def smooth_stft_ridge(ridge_Hz: np.ndarray, config: AnalysisConfig) -> np.ndarray:
    if ridge_Hz.size < 3 or not np.any(np.isfinite(ridge_Hz)):
        return ridge_Hz
    smooth_bins = max(3, int(config.stft_ridge_smooth_bins))
    if smooth_bins % 2 == 0:
        smooth_bins += 1
    if smooth_bins >= ridge_Hz.size:
        smooth_bins = ridge_Hz.size if ridge_Hz.size % 2 == 1 else ridge_Hz.size - 1
    if smooth_bins < 3:
        return ridge_Hz
    filled = pd.Series(ridge_Hz).interpolate(limit_direction="both").to_numpy(dtype=float)
    median_smoothed = signal.medfilt(filled, kernel_size=smooth_bins)
    polyorder = min(2, smooth_bins - 1)
    return signal.savgol_filter(median_smoothed, smooth_bins, polyorder, mode="interp")


def get_effective_stft_nperseg(point_count: int, sample_rate_Hz: float, config: AnalysisConfig) -> int:
    if point_count < 4:
        raise ValueError("STFT 有效窗口数据点过少")
    if config.stft_window_s is not None:
        stft_window_s = config.stft_window_s
        requested_points = int(round(stft_window_s * sample_rate_Hz))
    elif config.stft_nperseg is not None:
        requested_points = int(config.stft_nperseg)
    else:
        if config.stft_window_fraction <= 0:
            raise ValueError("stft_window_fraction 必须大于 0")
        stft_window_s = config.stft_window_fraction * get_nominal_half_cycle_duration_s(config)
        requested_points = int(round(stft_window_s * sample_rate_Hz))
    requested_points = max(2, requested_points)
    max_allowed_points = max(2, point_count // 2)
    nperseg = min(requested_points, max_allowed_points)
    if nperseg < requested_points:
        add_warning_once(
            config,
            (
                "STFT window is longer than half of the effective interval; "
                f"using nperseg={nperseg}."
            ),
        )
    return nperseg


def compute_stft_reference(
    time_s: np.ndarray, filtered_voltage_V: np.ndarray, sampling: SamplingInfo, config: AnalysisConfig
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    nperseg = get_effective_stft_nperseg(filtered_voltage_V.size, sampling.sample_rate_Hz, config)
    if config.stft_noverlap is None:
        overlap_fraction = float(np.clip(config.stft_overlap_fraction, 0.0, 0.99))
        noverlap = int(round(overlap_fraction * nperseg))
    elif config.stft_noverlap >= nperseg:
        noverlap = int(round(0.90 * nperseg))
    else:
        noverlap = config.stft_noverlap
    noverlap = max(0, min(noverlap, nperseg - 1))
    nfft = max(config.stft_nfft, nperseg)
    freq_Hz, rel_time_s, stft_matrix = signal.stft(
        filtered_voltage_V,
        fs=sampling.sample_rate_Hz,
        window=config.stft_window,
        nperseg=nperseg,
        noverlap=noverlap,
        nfft=nfft,
        boundary=None,
        padded=False,
    )
    power = np.abs(stft_matrix) ** 2
    if config.stft_power_smooth_freq_bins > 0 or config.stft_power_smooth_time_bins > 0:
        power_for_ridge = gaussian_filter(
            power,
            sigma=(config.stft_power_smooth_freq_bins, config.stft_power_smooth_time_bins),
            mode="nearest",
        )
    else:
        power_for_ridge = power
    band_mask = (freq_Hz >= config.bandpass_low_Hz) & (freq_Hz <= config.bandpass_high_Hz)
    if not np.any(band_mask):
        ridge_Hz = np.full(rel_time_s.shape, np.nan)
    else:
        band_power = power_for_ridge[band_mask, :]
        band_freq = freq_Hz[band_mask]
        ridge_Hz = band_freq[np.argmax(band_power, axis=0)]
        ridge_Hz = smooth_stft_ridge(ridge_Hz, config)
    stft_time_s = time_s[0] + rel_time_s
    return stft_time_s, freq_Hz, power_for_ridge, ridge_Hz


def stft_power_to_plot_db(power: np.ndarray, config: AnalysisConfig) -> tuple[np.ndarray, float, float]:
    power_db = 10.0 * np.log10(power + np.finfo(float).eps)
    finite_power_db = power_db[np.isfinite(power_db)]
    if finite_power_db.size == 0:
        return power_db, -config.stft_dynamic_range_dB, 0.0
    percentile = float(np.clip(config.stft_vmax_percentile, 90.0, 100.0))
    vmax = float(np.nanpercentile(finite_power_db, percentile))
    vmin = vmax - config.stft_dynamic_range_dB
    return power_db, vmin, vmax


def plot_frequency_trace_with_outline(
    axes: plt.Axes,
    time_values: np.ndarray,
    freq_values_MHz: np.ndarray,
    color: str,
    label: str,
    linewidth: float = 1.1,
    alpha: float = 1.0,
) -> None:
    finite_mask = np.isfinite(time_values) & np.isfinite(freq_values_MHz)
    if not np.any(finite_mask):
        return
    axes.plot(
        time_values[finite_mask],
        freq_values_MHz[finite_mask],
        color="black",
        lw=linewidth + 1.8,
        alpha=min(alpha, 0.9),
        solid_capstyle="round",
    )
    axes.plot(
        time_values[finite_mask],
        freq_values_MHz[finite_mask],
        color=color,
        lw=linewidth,
        alpha=alpha,
        label=label,
        solid_capstyle="round",
    )


def set_focused_frequency_ylim(axes: plt.Axes, config: AnalysisConfig, *freq_arrays_Hz: np.ndarray) -> None:
    finite_values = []
    for values in freq_arrays_Hz:
        array = np.asarray(values, dtype=float)
        array = array[np.isfinite(array) & (array > 0)]
        if array.size:
            finite_values.append(array)
    if finite_values:
        merged_values = np.concatenate(finite_values)
        percentile_high_Hz = float(np.nanpercentile(merged_values, 99.0))
        upper_Hz = max(config.bandpass_high_Hz, percentile_high_Hz) * 1.10
    else:
        upper_Hz = config.bandpass_high_Hz * 1.10
    lower_Hz = max(0.0, min(config.bandpass_low_Hz * 0.70, upper_Hz * 0.05))
    axes.set_ylim(lower_Hz / 1e6, upper_Hz / 1e6)


def sign_for_mode(mode: str) -> float:
    return 1.0 if mode == "up" else -1.0


def estimate_target_beat_from_bandwidth(mode: str, config: AnalysisConfig) -> float:
    half_duration_s = get_half_cycle_duration_s(mode, config)
    guard_time_s = get_effective_guard_time_s(half_duration_s, config)
    valid_duration_s = half_duration_s - 2.0 * guard_time_s
    if valid_duration_s <= 0:
        raise ValueError("保护区过大，无法根据目标带宽估算目标拍频")

    center_wavelength_m = config.center_wavelength_nm * 1e-9
    bandwidth_m = config.target_bandwidth_nm * 1e-9
    lambda_short_m = center_wavelength_m - 0.5 * bandwidth_m
    lambda_long_m = center_wavelength_m + 0.5 * bandwidth_m
    if lambda_short_m <= 0:
        raise ValueError("目标带宽过大，导致短波长端无效")

    delta_nu_Hz = abs(SPEED_OF_LIGHT_M_PER_S / lambda_short_m - SPEED_OF_LIGHT_M_PER_S / lambda_long_m)
    tau_s = config.group_index * config.delta_L_m / SPEED_OF_LIGHT_M_PER_S
    return tau_s * delta_nu_Hz / valid_duration_s


def estimate_target_beat_from_full_half_bandwidth(mode: str, config: AnalysisConfig) -> float:
    """按完整半周期估算目标带宽对应拍频，用于和实验光谱带宽直观对照。"""
    half_duration_s = get_half_cycle_duration_s(mode, config)
    center_wavelength_m = config.center_wavelength_nm * 1e-9
    bandwidth_m = config.target_bandwidth_nm * 1e-9
    lambda_short_m = center_wavelength_m - 0.5 * bandwidth_m
    lambda_long_m = center_wavelength_m + 0.5 * bandwidth_m
    if lambda_short_m <= 0:
        raise ValueError("目标带宽过大，导致短波长端无效")

    delta_nu_Hz = abs(SPEED_OF_LIGHT_M_PER_S / lambda_short_m - SPEED_OF_LIGHT_M_PER_S / lambda_long_m)
    tau_s = config.group_index * config.delta_L_m / SPEED_OF_LIGHT_M_PER_S
    return tau_s * delta_nu_Hz / half_duration_s


def nanmedian_ignore_empty_columns(values: np.ndarray, axis: int = 0) -> np.ndarray:
    """计算含 NaN 矩阵的中位数，允许某些 STFT 时间列整列无有效脊线。"""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        return np.nanmedian(values, axis=axis)


def drive_voltage_from_time(time_in_half_s: np.ndarray, mode: str, config: AnalysisConfig) -> np.ndarray:
    duration_s = get_half_cycle_duration_s(mode, config)
    voltage_span_V = config.high_level_V - config.low_level_V
    if mode == "up":
        return config.low_level_V + voltage_span_V * time_in_half_s / duration_s
    return config.high_level_V - voltage_span_V * time_in_half_s / duration_s


def convert_beat_to_optical_curves(
    time_s: np.ndarray,
    beat_freq_Hz: np.ndarray,
    mode: str,
    config: AnalysisConfig,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    tau_s = config.group_index * config.delta_L_m / SPEED_OF_LIGHT_M_PER_S
    dnu_dt_Hz_per_s = sign_for_mode(mode) * beat_freq_Hz / tau_s
    delta_nu_Hz = cumulative_trapezoid(dnu_dt_Hz_per_s, time_s, initial=0.0)
    nu0_Hz = SPEED_OF_LIGHT_M_PER_S / (config.center_wavelength_nm * 1e-9)
    wavelength_nm = SPEED_OF_LIGHT_M_PER_S / (nu0_Hz + delta_nu_Hz) * 1e9
    delta_lambda_nm = wavelength_nm - config.center_wavelength_nm
    return dnu_dt_Hz_per_s, delta_nu_Hz, wavelength_nm, delta_lambda_nm


def process_one_half(
    path: Path,
    time_s: np.ndarray,
    voltage_V: np.ndarray,
    mode: str,
    config: AnalysisConfig,
) -> HalfCycleResult:
    voltage_ac_V, filtered_voltage_V, sampling = preprocess_signal(time_s, voltage_V, config)
    full_beat_freq_Hz, full_beat_smooth_Hz = extract_instantaneous_beat_hilbert(
        time_s, filtered_voltage_V, sampling, config
    )
    mask, half_start_s, half_end_s, valid_start_s, valid_end_s, selection_records = select_valid_window(
        path.name,
        time_s,
        filtered_voltage_V,
        full_beat_freq_Hz,
        mode,
        config,
    )

    selected_time_abs_s = time_s[mask]
    selected_time_s = selected_time_abs_s - valid_start_s
    time_in_half_s = selected_time_abs_s - half_start_s
    selected_filtered_voltage_V = filtered_voltage_V[mask]
    selected_raw_voltage_V = voltage_ac_V[mask]
    selected_sampling = estimate_sampling_info(selected_time_s)
    # Hilbert 相位在信号两端天然容易振铃；先在完整采集段上提取，再截取有效窗口，避免人为制造窗口端点伪峰。
    selected_beat_Hz = full_beat_freq_Hz[mask]
    selected_beat_smooth_Hz = full_beat_smooth_Hz[mask]

    stft_time_s, stft_freq_Hz, stft_power, stft_ridge_Hz = compute_stft_reference(
        selected_time_s, selected_filtered_voltage_V, selected_sampling, config
    )
    if stft_time_s.size >= 2 and np.all(np.isfinite(stft_ridge_Hz)):
        stft_ridge_interp_Hz = np.interp(
            selected_time_s,
            stft_time_s,
            stft_ridge_Hz,
            left=np.nan,
            right=np.nan,
        )
    else:
        stft_ridge_interp_Hz = np.full(selected_time_abs_s.shape, np.nan)

    dnu_dt_Hz_per_s, delta_nu_Hz, wavelength_nm, delta_lambda_nm = convert_beat_to_optical_curves(
        selected_time_s,
        selected_beat_smooth_Hz,
        mode,
        config,
    )
    drive_voltage_V = drive_voltage_from_time(time_in_half_s, mode, config)

    return HalfCycleResult(
        file_name=path.name,
        mode=mode,
        raw_time_s=time_s,
        raw_voltage_V=voltage_V,
        filtered_voltage_V=filtered_voltage_V,
        time_s=selected_time_s,
        time_abs_s=selected_time_abs_s,
        time_in_half_s=time_in_half_s,
        raw_selected_voltage_V=selected_raw_voltage_V,
        filtered_selected_voltage_V=selected_filtered_voltage_V,
        beat_freq_Hz=selected_beat_Hz,
        beat_freq_smooth_Hz=selected_beat_smooth_Hz,
        stft_time_s=stft_time_s,
        stft_freq_Hz=stft_freq_Hz,
        stft_power=stft_power,
        stft_ridge_Hz=stft_ridge_Hz,
        stft_ridge_interp_Hz=stft_ridge_interp_Hz,
        dnu_dt_Hz_per_s=dnu_dt_Hz_per_s,
        delta_nu_Hz=delta_nu_Hz,
        wavelength_nm=wavelength_nm,
        delta_lambda_nm=delta_lambda_nm,
        drive_voltage_V=drive_voltage_V,
        sampling=sampling,
        valid_start_s=valid_start_s,
        valid_end_s=valid_end_s,
        half_start_s=half_start_s,
        half_end_s=half_end_s,
        window_selection_records=selection_records,
    )


def result_to_dataframe(result: HalfCycleResult) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "file_name": result.file_name,
            "mode": result.mode,
            "time_s": result.time_s,
            "time_abs_s": result.time_abs_s,
            "time_in_half_s": result.time_in_half_s,
            "raw_voltage_ac_V": result.raw_selected_voltage_V,
            "filtered_voltage_V": result.filtered_selected_voltage_V,
            "beat_freq_Hz": result.beat_freq_Hz,
            "beat_freq_smooth_Hz": result.beat_freq_smooth_Hz,
            "stft_ridge_Hz": result.stft_ridge_interp_Hz,
            "dnu_dt_Hz_per_s": result.dnu_dt_Hz_per_s,
            "delta_nu_Hz": result.delta_nu_Hz,
            "wavelength_nm": result.wavelength_nm,
            "delta_lambda_nm": result.delta_lambda_nm,
            "drive_voltage_V": result.drive_voltage_V,
        }
    )


def save_single_data(result: HalfCycleResult, output_dirs: dict[str, Path]) -> Path:
    output_path = output_dirs["data_single"] / f"{Path(result.file_name).stem}_{result.mode}_processed.csv"
    result_to_dataframe(result).to_csv(output_path, index=False, encoding="utf-8-sig")
    stft_path = output_dirs["data_single"] / f"{Path(result.file_name).stem}_{result.mode}_stft_ridge.csv"
    pd.DataFrame(
        {
            "file_name": result.file_name,
            "mode": result.mode,
            "time_abs_s": result.stft_time_s + result.valid_start_s,
            "time_s": result.stft_time_s,
            "stft_ridge_Hz": result.stft_ridge_Hz,
        }
    ).to_csv(stft_path, index=False, encoding="utf-8-sig")
    return output_path


def plot_single_result(result: HalfCycleResult, output_dirs: dict[str, Path], config: AnalysisConfig) -> None:
    if config.skip_figures:
        return
    stem = Path(result.file_name).stem
    figure_dir = output_dirs["figures_single"]

    fig, axes = plt.subplots(3, 1, figsize=(10, 8), constrained_layout=True)
    axes[0].plot(result.raw_time_s * 1e6, result.raw_voltage_V, lw=0.8)
    axes[0].axvspan(result.half_start_s * 1e6, result.half_end_s * 1e6, color="tab:blue", alpha=0.08)
    axes[0].axvspan(result.valid_start_s * 1e6, result.valid_end_s * 1e6, color="tab:orange", alpha=0.25)
    axes[0].axvline(result.valid_start_s * 1e6, color="tab:orange", lw=0.9)
    axes[0].axvline(result.valid_end_s * 1e6, color="tab:orange", lw=0.9)
    axes[0].text(
        result.valid_start_s * 1e6,
        0.98,
        f"selected {result.valid_start_s * 1e6:.3f}-{result.valid_end_s * 1e6:.3f} us",
        transform=axes[0].get_xaxis_transform(),
        va="top",
        ha="left",
        fontsize=8,
        color="tab:orange",
    )
    axes[0].set_title(f"{result.file_name} 原始波形与有效窗口 ({result.mode})")
    axes[0].set_xlabel("time (us)")
    axes[0].set_ylabel("voltage (V)")

    axes[1].plot(result.time_s * 1e9, result.filtered_selected_voltage_V, lw=0.8)
    axes[1].set_title("带通滤波后有效窗口波形")
    axes[1].set_xlabel("valid time (ns)")
    axes[1].set_ylabel("voltage (V)")

    freqs_Hz, spectrum = compute_fft_spectrum(result.raw_selected_voltage_V, result.sampling.sample_rate_Hz)
    axes[2].plot(freqs_Hz / 1e6, spectrum, lw=0.8)
    axes[2].axvspan(config.bandpass_low_Hz / 1e6, config.bandpass_high_Hz / 1e6, color="tab:green", alpha=0.2)
    axes[2].set_xlim(0, max(config.bandpass_high_Hz * 1.4 / 1e6, 250))
    axes[2].set_title("有效窗口 FFT 参考")
    axes[2].set_xlabel("frequency (MHz)")
    axes[2].set_ylabel("amplitude (a.u.)")
    fig.savefig(figure_dir / f"{stem}_{result.mode}_waveform_fft.png", dpi=config.figure_dpi)
    plt.close(fig)

    raw_voltage_ac_V = result.raw_voltage_V - np.mean(result.raw_voltage_V)
    raw_stft_time_s, raw_stft_freq_Hz, raw_stft_power, raw_stft_ridge_Hz = compute_stft_reference(
        result.raw_time_s,
        raw_voltage_ac_V,
        result.sampling,
        config,
    )
    raw_plot_max_Hz = max(config.raw_stft_plot_max_Hz, config.bandpass_high_Hz * 1.15)
    raw_freq_mask = (raw_stft_freq_Hz >= 0.0) & (raw_stft_freq_Hz <= raw_plot_max_Hz)
    fig, axes = plt.subplots(2, 1, figsize=(10, 7), constrained_layout=True)
    axes[0].plot(result.raw_time_s * 1e6, result.raw_voltage_V, lw=0.7)
    axes[0].axvspan(result.half_start_s * 1e6, result.half_end_s * 1e6, color="tab:blue", alpha=0.08)
    axes[0].axvspan(result.valid_start_s * 1e6, result.valid_end_s * 1e6, color="tab:orange", alpha=0.25)
    axes[0].set_title(f"{result.file_name} 原始波形")
    axes[0].set_xlabel("time (us)")
    axes[0].set_ylabel("voltage (V)")

    raw_power_db, raw_vmin, raw_vmax = stft_power_to_plot_db(
        raw_stft_power[raw_freq_mask, :],
        config,
    )
    mesh = axes[1].pcolormesh(
        raw_stft_time_s * 1e6,
        raw_stft_freq_Hz[raw_freq_mask] / 1e6,
        raw_power_db,
        shading="auto",
        cmap=config.stft_colormap,
        vmin=raw_vmin,
        vmax=raw_vmax,
    )
    plot_frequency_trace_with_outline(
        axes[1],
        raw_stft_time_s * 1e6,
        raw_stft_ridge_Hz / 1e6,
        color="white",
        label="STFT ridge",
        linewidth=1.1,
    )
    axes[1].axhspan(config.bandpass_low_Hz / 1e6, config.bandpass_high_Hz / 1e6, color="lime", alpha=0.12)
    axes[1].axvspan(result.half_start_s * 1e6, result.half_end_s * 1e6, color="white", alpha=0.04)
    axes[1].axvspan(result.valid_start_s * 1e6, result.valid_end_s * 1e6, color="white", alpha=0.08)
    axes[1].set_ylim(0.0, raw_plot_max_Hz / 1e6)
    axes[1].set_title("原始波形 STFT 时频图")
    axes[1].set_xlabel("time (us)")
    axes[1].set_ylabel("frequency (MHz)")
    axes[1].legend(loc="upper right")
    fig.colorbar(mesh, ax=axes[1], label="power (dB)")
    fig.savefig(figure_dir / f"{stem}_{result.mode}_raw_waveform_stft.png", dpi=config.figure_dpi)
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(10, 7), constrained_layout=True)
    axes[0].plot(result.time_s * 1e9, result.beat_freq_Hz / 1e6, color="0.75", lw=0.6, label="Hilbert raw")
    axes[0].plot(result.time_s * 1e9, result.beat_freq_smooth_Hz / 1e6, color="tab:blue", lw=1.0, label="Hilbert smooth")
    axes[0].plot(result.time_s * 1e9, result.stft_ridge_interp_Hz / 1e6, color="tab:red", lw=1.0, label="STFT ridge")
    axes[0].set_title("Hilbert 瞬时拍频与 STFT 脊线对照")
    axes[0].set_xlabel("valid time (ns)")
    axes[0].set_ylabel("beat frequency (MHz)")
    set_focused_frequency_ylim(
        axes[0],
        config,
        result.beat_freq_smooth_Hz,
        result.stft_ridge_interp_Hz,
    )
    axes[0].legend()

    stft_time_ns = result.stft_time_s * 1e9
    stft_power_db, stft_vmin, stft_vmax = stft_power_to_plot_db(
        result.stft_power,
        config,
    )
    mesh = axes[1].pcolormesh(
        stft_time_ns,
        result.stft_freq_Hz / 1e6,
        stft_power_db,
        shading="auto",
        cmap=config.stft_colormap,
        vmin=stft_vmin,
        vmax=stft_vmax,
    )
    plot_frequency_trace_with_outline(
        axes[1],
        stft_time_ns,
        result.stft_ridge_Hz / 1e6,
        color="white",
        label="STFT ridge",
        linewidth=1.2,
    )
    plot_frequency_trace_with_outline(
        axes[1],
        result.time_s * 1e9,
        result.beat_freq_smooth_Hz / 1e6,
        color="cyan",
        label="Hilbert",
        linewidth=0.8,
        alpha=0.85,
    )
    axes[1].set_ylim(config.bandpass_low_Hz / 1e6, config.bandpass_high_Hz / 1e6)
    axes[1].set_title("时频分析图对照参考")
    axes[1].set_xlabel("valid time (ns)")
    axes[1].set_ylabel("frequency (MHz)")
    axes[1].legend(loc="upper right")
    fig.colorbar(mesh, ax=axes[1], label="power (dB)")
    fig.savefig(figure_dir / f"{stem}_{result.mode}_time_frequency_reference.png", dpi=config.figure_dpi)
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(10, 7), constrained_layout=True)
    axes[0].plot(result.time_s * 1e9, result.delta_nu_Hz / 1e9, lw=1.0)
    axes[0].set_title("相对光频变化")
    axes[0].set_xlabel("valid time (ns)")
    axes[0].set_ylabel("delta nu (GHz)")
    axes[1].plot(result.time_s * 1e9, result.delta_lambda_nm, lw=1.0, color="tab:purple")
    axes[1].set_title("相对波长变化")
    axes[1].set_xlabel("valid time (ns)")
    axes[1].set_ylabel("delta lambda (nm)")
    fig.savefig(figure_dir / f"{stem}_{result.mode}_optical_curves.png", dpi=config.figure_dpi)
    plt.close(fig)


def compute_fft_spectrum(voltage_V: np.ndarray, sample_rate_Hz: float) -> tuple[np.ndarray, np.ndarray]:
    window = np.hanning(voltage_V.size)
    spectrum = np.abs(np.fft.rfft((voltage_V - np.mean(voltage_V)) * window))
    freqs_Hz = np.fft.rfftfreq(voltage_V.size, d=1.0 / sample_rate_Hz)
    if spectrum.max() > 0:
        spectrum = spectrum / spectrum.max()
    return freqs_Hz, spectrum


def common_time_axis(results: list[HalfCycleResult], config: AnalysisConfig) -> np.ndarray:
    valid_duration_s = min(float(result.time_s[-1]) for result in results)
    point_count = min(config.summary_grid_points, min(result.time_s.size for result in results))
    return np.linspace(0.0, valid_duration_s, point_count)


def align_curve(time_s: np.ndarray, values: np.ndarray, target_time_s: np.ndarray) -> np.ndarray:
    # 由于示波器时间零点未必与有效窗口边界精确对齐，汇总网格两端用邻近端点补齐。
    return np.interp(target_time_s, time_s, values)


def compute_summary(results: list[HalfCycleResult], mode: str, config: AnalysisConfig) -> dict[str, np.ndarray]:
    grid_time_s = common_time_axis(results, config)
    beat_matrix = np.vstack(
        [align_curve(result.time_s, result.beat_freq_smooth_Hz, grid_time_s) for result in results]
    )
    dnu_matrix = np.vstack(
        [align_curve(result.time_s, result.delta_nu_Hz, grid_time_s) for result in results]
    )
    lambda_matrix = np.vstack(
        [align_curve(result.time_s, result.delta_lambda_nm, grid_time_s) for result in results]
    )
    stft_matrix = np.vstack(
        [align_curve(result.time_s, result.stft_ridge_interp_Hz, grid_time_s) for result in results]
    )
    drive_voltage_matrix = np.vstack(
        [align_curve(result.time_s, result.drive_voltage_V, grid_time_s) for result in results]
    )
    time_in_half_matrix = np.vstack(
        [align_curve(result.time_s, result.time_in_half_s, grid_time_s) for result in results]
    )

    summary = {
        "time_s": grid_time_s,
        "beat_mean_Hz": np.nanmean(beat_matrix, axis=0),
        "beat_median_Hz": np.nanmedian(beat_matrix, axis=0),
        "beat_std_Hz": np.nanstd(beat_matrix, axis=0),
        "beat_min_Hz": np.nanmin(beat_matrix, axis=0),
        "beat_max_Hz": np.nanmax(beat_matrix, axis=0),
        "stft_ridge_median_Hz": nanmedian_ignore_empty_columns(stft_matrix, axis=0),
        "delta_nu_mean_Hz": np.nanmean(dnu_matrix, axis=0),
        "delta_nu_median_Hz": np.nanmedian(dnu_matrix, axis=0),
        "delta_lambda_mean_nm": np.nanmean(lambda_matrix, axis=0),
        "delta_lambda_median_nm": np.nanmedian(lambda_matrix, axis=0),
        "drive_voltage_median_V": np.nanmedian(drive_voltage_matrix, axis=0),
        "time_in_half_median_s": np.nanmedian(time_in_half_matrix, axis=0),
    }

    target_beat = config.target_beat_freq_Hz
    if target_beat is None:
        if config.target_beat_from_bandwidth:
            target_beat = estimate_target_beat_from_bandwidth(mode, config)
            if target_beat < config.bandpass_low_Hz or target_beat > config.bandpass_high_Hz:
                add_warning_once(
                    config,
                    (
                        f"{mode} 由 {config.target_bandwidth_nm:.6g} nm 目标带宽估算的目标拍频为 "
                        f"{target_beat:.6e} Hz，超出当前带通范围 "
                        f"{config.bandpass_low_Hz:.6e}-{config.bandpass_high_Hz:.6e} Hz"
                    ),
                )
        else:
            target_beat = float(np.nanmedian(summary["beat_median_Hz"]))
    summary["target_beat_freq_Hz"] = np.full(grid_time_s.shape, target_beat)
    summary["mode_label"] = np.array([mode] * grid_time_s.size)
    return summary


def save_summary_data(summary: dict[str, np.ndarray], mode: str, output_dirs: dict[str, Path]) -> Path:
    dataframe = pd.DataFrame(
        {
            "mode": summary["mode_label"],
            "time_s": summary["time_s"],
            "beat_mean_Hz": summary["beat_mean_Hz"],
            "beat_median_Hz": summary["beat_median_Hz"],
            "beat_std_Hz": summary["beat_std_Hz"],
            "beat_min_Hz": summary["beat_min_Hz"],
            "beat_max_Hz": summary["beat_max_Hz"],
            "stft_ridge_median_Hz": summary["stft_ridge_median_Hz"],
            "delta_nu_mean_Hz": summary["delta_nu_mean_Hz"],
            "delta_nu_median_Hz": summary["delta_nu_median_Hz"],
            "delta_lambda_mean_nm": summary["delta_lambda_mean_nm"],
            "delta_lambda_median_nm": summary["delta_lambda_median_nm"],
            "drive_voltage_median_V": summary["drive_voltage_median_V"],
            "time_in_half_median_s": summary["time_in_half_median_s"],
            "target_beat_freq_Hz": summary["target_beat_freq_Hz"],
        }
    )
    path = output_dirs["data_summary"] / f"batch_statistics_{mode}.csv"
    dataframe.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def save_calibration(summary: dict[str, np.ndarray], mode: str, config: AnalysisConfig, output_dirs: dict[str, Path]) -> Path:
    fallback_guard_time_s = get_effective_guard_time_s(get_half_cycle_duration_s(mode, config), config)
    time_in_half_s = summary.get("time_in_half_median_s", summary["time_s"] + fallback_guard_time_s)
    drive_voltage_V = summary.get("drive_voltage_median_V", drive_voltage_from_time(time_in_half_s, mode, config))
    tau_s = config.group_index * config.delta_L_m / SPEED_OF_LIGHT_M_PER_S
    dnu_dt_Hz_per_s = sign_for_mode(mode) * summary["beat_median_Hz"] / tau_s
    delta_nu_Hz = cumulative_trapezoid(dnu_dt_Hz_per_s, summary["time_s"], initial=0.0)
    delta_lambda_nm = -((config.center_wavelength_nm * 1e-9) ** 2) / SPEED_OF_LIGHT_M_PER_S * delta_nu_Hz * 1e9
    path = output_dirs["data_summary"] / f"calibration_{mode}.csv"
    pd.DataFrame(
        {
            "time_s": summary["time_s"],
            "time_in_half_s": time_in_half_s,
            "drive_voltage_V": drive_voltage_V,
            "beat_freq_Hz": summary["beat_median_Hz"],
            "stft_ridge_Hz": summary["stft_ridge_median_Hz"],
            "dnu_dt_Hz_per_s": dnu_dt_Hz_per_s,
            "delta_nu_Hz": delta_nu_Hz,
            "delta_lambda_nm": delta_lambda_nm,
        }
    ).to_csv(path, index=False, encoding="utf-8-sig")
    summary["calibration_delta_nu_Hz"] = delta_nu_Hz
    summary["calibration_drive_voltage_V"] = drive_voltage_V
    return path


def build_inverse_calibration(
    delta_nu_Hz: np.ndarray, drive_voltage_V: np.ndarray, mode: str, config: AnalysisConfig
) -> tuple[PchipInterpolator, tuple[float, float], float]:
    finite_mask = np.isfinite(delta_nu_Hz) & np.isfinite(drive_voltage_V)
    x = delta_nu_Hz[finite_mask]
    y = drive_voltage_V[finite_mask]
    if x.size < 4:
        raise ValueError(f"{mode} 标定点过少，无法构造补偿反函数")

    expected_sign = sign_for_mode(mode)
    diff = np.diff(x)
    if expected_sign > 0:
        monotonic_fraction = float(np.mean(diff >= 0))
    else:
        monotonic_fraction = float(np.mean(diff <= 0))
    if monotonic_fraction < 0.98:
        config.warnings.append(
            f"{mode} 标定曲线单调性比例为 {monotonic_fraction:.3f}，反函数结果需谨慎检查"
        )

    order = np.argsort(x)
    x_sorted = x[order]
    y_sorted = y[order]
    unique_x, unique_indices = np.unique(x_sorted, return_index=True)
    unique_y = y_sorted[unique_indices]
    if unique_x.size < 4:
        raise ValueError(f"{mode} 标定曲线重复点过多，无法构造 PCHIP 反函数")
    interpolator = PchipInterpolator(unique_x, unique_y, extrapolate=False)
    return interpolator, (float(unique_x[0]), float(unique_x[-1])), monotonic_fraction


def make_compensation_dataframe(
    summary: dict[str, np.ndarray],
    mode: str,
    config: AnalysisConfig,
) -> tuple[pd.DataFrame, dict[str, float]]:
    half_duration_s = get_half_cycle_duration_s(mode, config)
    guard_time_s = get_effective_guard_time_s(half_duration_s, config)
    valid_duration_s = half_duration_s - 2.0 * guard_time_s
    time_in_half_s = np.linspace(0.0, half_duration_s, config.num_awg_points)
    valid_mask = (time_in_half_s >= guard_time_s) & (
        time_in_half_s <= half_duration_s - guard_time_s
    )

    target_beat_Hz = float(summary["target_beat_freq_Hz"][0])
    tau_s = config.group_index * config.delta_L_m / SPEED_OF_LIGHT_M_PER_S
    target_slope_Hz_per_s = sign_for_mode(mode) * target_beat_Hz / tau_s
    target_valid_time_s = np.clip(time_in_half_s - guard_time_s, 0.0, valid_duration_s)
    target_delta_nu_Hz = target_slope_Hz_per_s * target_valid_time_s

    inverse, delta_range, monotonic_fraction = build_inverse_calibration(
        summary["calibration_delta_nu_Hz"],
        summary["calibration_drive_voltage_V"],
        mode,
        config,
    )
    clipped_delta_nu_Hz = np.clip(target_delta_nu_Hz, delta_range[0], delta_range[1])
    target_clip_ratio = float(np.mean(clipped_delta_nu_Hz != target_delta_nu_Hz))
    compensation_voltage_V = inverse(clipped_delta_nu_Hz)
    original_ramp_voltage_V = drive_voltage_from_time(time_in_half_s, mode, config)

    # 转折点保护区不参与反函数补偿，输出中保留原始线性 Ramp 作为平滑衔接参考。
    compensation_voltage_V = np.where(valid_mask, compensation_voltage_V, original_ramp_voltage_V)
    voltage_before_clip_V = compensation_voltage_V.copy()
    compensation_voltage_V = np.clip(compensation_voltage_V, config.low_level_V, config.high_level_V)
    voltage_clip_ratio = float(np.mean(compensation_voltage_V != voltage_before_clip_V))

    normalized_value = (compensation_voltage_V - config.low_level_V) / (
        config.high_level_V - config.low_level_V
    )
    dataframe = pd.DataFrame(
        {
            "mode": mode,
            "time_s": time_in_half_s,
            "voltage_V": compensation_voltage_V,
            "normalized_value": normalized_value,
            "target_delta_nu_Hz": target_delta_nu_Hz,
            "target_beat_freq_Hz": target_beat_Hz,
            "is_guard_region": ~valid_mask,
            "original_ramp_voltage_V": original_ramp_voltage_V,
        }
    )
    metrics = {
        "target_beat_freq_Hz": target_beat_Hz,
        "target_delta_clip_ratio": target_clip_ratio,
        "voltage_clip_ratio": voltage_clip_ratio,
        "calibration_monotonic_fraction": monotonic_fraction,
    }
    return dataframe, metrics


def save_compensation(
    summary: dict[str, np.ndarray],
    mode: str,
    config: AnalysisConfig,
    output_dirs: dict[str, Path],
) -> tuple[Path, dict[str, float]]:
    dataframe, metrics = make_compensation_dataframe(summary, mode, config)
    path = output_dirs["compensation"] / f"compensation_{mode}.csv"
    dataframe.to_csv(path, index=False, encoding="utf-8-sig")
    return path, metrics


def format_frequency_label(freq_Hz: float) -> str:
    if freq_Hz >= 1e9:
        value = freq_Hz / 1e9
        unit = "GHz"
    elif freq_Hz >= 1e6:
        value = freq_Hz / 1e6
        unit = "MHz"
    elif freq_Hz >= 1e3:
        value = freq_Hz / 1e3
        unit = "kHz"
    else:
        value = freq_Hz
        unit = "Hz"
    text = f"{value:.6g}".replace(".", "p")
    return f"{text}{unit}"


def save_plain_two_column_waveform_csv(
    time_s: np.ndarray,
    normalized_voltage: np.ndarray,
    config: AnalysisConfig,
    output_dirs: dict[str, Path],
) -> Path:
    # 审计用普通两列表：time 为秒，normalized_voltage 为按 low/high 归一化后的 0~1 电压。
    normalized_voltage = np.asarray(normalized_voltage, dtype=float)
    out_of_range_mask = (normalized_voltage < -1e-9) | (normalized_voltage > 1.0 + 1e-9)
    if np.any(out_of_range_mask):
        add_warning_once(config, "归一化电压存在超出 0~1 的点，已在导出 CSV 中裁剪")
        normalized_voltage = np.clip(normalized_voltage, 0.0, 1.0)

    iteration = 0 if config.compensation_iteration is None else config.compensation_iteration
    two_column_path = (
        output_dirs["compensation"]
        / f"compensation_{format_frequency_label(config.mod_freq_Hz)}_iter{iteration}_plain_two_column.csv"
    )
    pd.DataFrame(
        {
            "time": np.asarray(time_s, dtype=float),
            "normalized_voltage": normalized_voltage,
        }
    ).to_csv(two_column_path, index=False, encoding="utf-8", lineterminator="\n")
    validate_plain_two_column_waveform_csv(two_column_path)
    return two_column_path


def save_easywave_native_csv(
    normalized_voltage: np.ndarray,
    config: AnalysisConfig,
    output_dirs: dict[str, Path],
) -> Path:
    # EasyWave/信号源原生 CSV：前 5 行为波形元数据，随后 7 个空行，数据区仅为 xpos,value。
    # xpos 是从 1 开始的整数点号；value 是 0~1 归一化电压，不是秒单位时间。
    normalized_voltage = np.asarray(normalized_voltage, dtype=float)
    out_of_range_mask = (normalized_voltage < -1e-9) | (normalized_voltage > 1.0 + 1e-9)
    if np.any(out_of_range_mask):
        add_warning_once(config, "EasyWave 归一化电压存在超出 0~1 的点，已在原生 CSV 中裁剪")
        normalized_voltage = np.clip(normalized_voltage, 0.0, 1.0)

    iteration = 0 if config.compensation_iteration is None else config.compensation_iteration
    easywave_path = (
        output_dirs["compensation"]
        / f"compensation_{format_frequency_label(config.mod_freq_Hz)}_iter{iteration}_easywave.csv"
    )
    amp_value = config.awg_vpp_V if config.awg_vpp_V is not None else 2.0
    offset_value = config.awg_offset_V if config.awg_offset_V is not None else 0.0
    lines = [
        f"data length,{normalized_voltage.size}",
        f"frequency,{config.mod_freq_Hz:.6f}",
        f"amp,{amp_value:.6f}",
        f"offset,{offset_value:.6f}",
        "phase,0.000000",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "xpos,value",
    ]
    lines.extend(
        f"{index},{value:.9g}"
        for index, value in enumerate(normalized_voltage, start=1)
    )
    easywave_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8", newline="")
    validate_easywave_native_csv(easywave_path, expected_points=normalized_voltage.size)
    print(
        "EasyWave native CSV: "
        f"{easywave_path}；数据段为 xpos,value；xpos=1..N 点号；value 为 0~1 归一化电压"
    )
    return easywave_path


def validate_plain_two_column_waveform_csv(path: Path) -> None:
    check = pd.read_csv(path, nrows=5)
    expected_columns = ["time", "normalized_voltage"]
    if check.columns.tolist() != expected_columns or check.shape[1] != 2:
        raise ValueError(f"普通两列 CSV 检查失败：{path}，实际列为 {check.columns.tolist()}")


def validate_easywave_native_csv(path: Path, expected_points: int) -> None:
    raw_bytes = path.read_bytes()
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"EasyWave CSV 不应包含 UTF-8 BOM：{path}")
    text = raw_bytes.decode("utf-8")
    lines = text.splitlines()
    if len(lines) < expected_points + 13:
        raise ValueError(f"EasyWave CSV 行数不足：{path}")
    expected_prefix = [
        f"data length,{expected_points}",
        f"frequency,",
        "amp,",
        "offset,",
        "phase,",
    ]
    for line, prefix in zip(lines[:5], expected_prefix):
        if not line.startswith(prefix):
            raise ValueError(f"EasyWave CSV 文件头检查失败：{path}，行内容为 {line!r}")
    if lines[12] != "xpos,value":
        raise ValueError(f"EasyWave CSV 数据表头必须为 xpos,value：{path}")
    if len(lines[13:]) != expected_points:
        raise ValueError(f"EasyWave CSV 数据点数不等于 {expected_points}：{path}")
    first_row = lines[13].split(",")
    last_row = lines[12 + expected_points].split(",")
    if first_row[0] != "1" or last_row[0] != str(expected_points):
        raise ValueError(f"EasyWave CSV xpos 应从 1 到 {expected_points}：{path}")


def save_experiment_record(
    files: list[Path],
    config: AnalysisConfig,
    output_dirs: dict[str, Path],
    generated_files: list[Path],
) -> Path:
    easywave_files = [path for path in generated_files if path.name.endswith("_easywave.csv")]
    full_compensation_files = [path for path in generated_files if path.name == "compensation_full_cycle.csv"]
    up_compensation_files = [path for path in generated_files if path.name == "compensation_up.csv"]

    normalized_definition = "normalized_voltage=(V_comp-low_level_V)/(high_level_V-low_level_V), 0_to_1"
    rows: list[dict[str, object]] = []
    for path in files:
        rows.append(
            {
                "dataset_name": config.dataset_name,
                "compensation_iteration": config.compensation_iteration,
                "oscilloscope_file_name": path.name,
                "oscilloscope_file_path": str(path),
                "mod_freq_Hz": config.mod_freq_Hz,
                "target_bandwidth_nm": config.target_bandwidth_nm,
                "measured_bandwidth_nm": config.measured_bandwidth_nm,
                "normalization_high_level_V": config.high_level_V,
                "normalization_low_level_V": config.low_level_V,
                "awg_high_level_V": config.awg_high_level_V,
                "awg_low_level_V": config.awg_low_level_V,
                "awg_vpp_V": config.awg_vpp_V,
                "awg_offset_V": config.awg_offset_V,
                "normalization_definition": normalized_definition,
                "easywave_csv": str(easywave_files[0]) if easywave_files else "",
                "compensation_up_csv": str(up_compensation_files[0]) if up_compensation_files else "",
                "compensation_full_cycle_csv": str(full_compensation_files[0]) if full_compensation_files else "",
                "experiment_note": config.experiment_note,
            }
        )
    record_path = output_dirs["data_summary"] / "experiment_record.csv"
    pd.DataFrame(rows).to_csv(record_path, index=False, encoding="utf-8-sig")
    return record_path


def evaluate_simple_up_compensation(
    time_s: np.ndarray,
    coefficients: np.ndarray,
    config: AnalysisConfig,
) -> tuple[np.ndarray, np.ndarray]:
    half_duration_s = get_nominal_half_cycle_duration_s(config)
    s = np.clip(time_s / half_duration_s, 0.0, 1.0)
    x = 2.0 * s - 1.0
    polynomial = (
        coefficients[0]
        + coefficients[1] * x
        + coefficients[2] * x**2
        + coefficients[3] * x**3
    )
    y = s + s * (1.0 - s) * polynomial
    voltage_V = config.low_level_V + (config.high_level_V - config.low_level_V) * y
    return y, voltage_V


def fit_simple_up_compensation_function(
    compensation_dataframe: pd.DataFrame,
    config: AnalysisConfig,
) -> tuple[np.ndarray, dict[str, float]]:
    half_duration_s = get_nominal_half_cycle_duration_s(config)
    time_s = compensation_dataframe["time_s"].to_numpy(dtype=float)
    voltage_V = compensation_dataframe["voltage_V"].to_numpy(dtype=float)
    voltage_span_V = config.high_level_V - config.low_level_V

    s = np.clip(time_s / half_duration_s, 0.0, 1.0)
    y_measured = (voltage_V - config.low_level_V) / voltage_span_V
    finite_mask = np.isfinite(s) & np.isfinite(y_measured)
    s = s[finite_mask]
    y_measured = y_measured[finite_mask]

    if s.size < 8:
        raise ValueError("上升半周期补偿点过少，无法拟合简单补偿函数")

    x = 2.0 * s - 1.0
    envelope = s * (1.0 - s)
    basis = np.column_stack(
        [
            envelope,
            envelope * x,
            envelope * x**2,
            envelope * x**3,
        ]
    )
    target = y_measured - s
    coefficients, *_ = np.linalg.lstsq(basis, target, rcond=None)
    y_fit, voltage_fit_V = evaluate_simple_up_compensation(time_s, coefficients, config)

    fit_error_V = voltage_fit_V[finite_mask] - (
        y_measured * voltage_span_V + config.low_level_V
    )
    metrics = {
        "fit_rmse_V": float(np.sqrt(np.mean(fit_error_V**2))),
        "fit_max_abs_error_V": float(np.max(np.abs(fit_error_V))),
        "y_min": float(np.min(y_fit)),
        "y_max": float(np.max(y_fit)),
        "voltage_min_V": float(np.min(voltage_fit_V)),
        "voltage_max_V": float(np.max(voltage_fit_V)),
    }
    return coefficients, metrics


def save_simple_up_function_and_easywave(
    compensation_dataframe: pd.DataFrame,
    config: AnalysisConfig,
    output_dirs: dict[str, Path],
) -> tuple[Path, Path, Path, Path, dict[str, float]]:
    coefficients, metrics = fit_simple_up_compensation_function(compensation_dataframe, config)
    coefficient_path = output_dirs["compensation"] / "compensation_function_up.txt"
    period_s = get_period_s(config)
    half_duration_s = get_nominal_half_cycle_duration_s(config)
    voltage_span_V = config.high_level_V - config.low_level_V

    # 写出人工可读的简单函数，便于直接复制到 AWG 或后续脚本中。
    lines = [
        "Simple up-half compensation function",
        "",
        "s = t / T_half",
        f"T_half_s = {half_duration_s:.12e}",
        f"period_s = {period_s:.12e}",
        f"mod_freq_Hz = {config.mod_freq_Hz:.12e}",
        f"V_low_V = {config.low_level_V:.12g}",
        f"V_high_V = {config.high_level_V:.12g}",
        "",
        "y(s) = s + s*(1-s)*(a0 + a1*(2s-1) + a2*(2s-1)^2 + a3*(2s-1)^3)",
        "V_comp_up(s) = V_low + (V_high - V_low) * y(s)",
        "",
        f"a0 = {coefficients[0]:.16e}",
        f"a1 = {coefficients[1]:.16e}",
        f"a2 = {coefficients[2]:.16e}",
        f"a3 = {coefficients[3]:.16e}",
        "",
        f"fit_rmse_V = {metrics['fit_rmse_V']:.16e}",
        f"fit_max_abs_error_V = {metrics['fit_max_abs_error_V']:.16e}",
        f"fit_voltage_min_V = {metrics['voltage_min_V']:.16e}",
        f"fit_voltage_max_V = {metrics['voltage_max_V']:.16e}",
    ]
    coefficient_path.write_text("\n".join(lines), encoding="utf-8-sig")

    time_s = np.linspace(0.0, period_s, config.num_awg_points, endpoint=False)
    up_mask = time_s < half_duration_s
    voltage_V = np.empty_like(time_s)

    _y_up, voltage_up_V = evaluate_simple_up_compensation(time_s[up_mask], coefficients, config)
    voltage_V[up_mask] = np.clip(voltage_up_V, config.low_level_V, config.high_level_V)

    down_time_s = time_s[~up_mask] - half_duration_s
    down_s = np.clip(down_time_s / half_duration_s, 0.0, 1.0)
    voltage_V[~up_mask] = np.clip(
        config.high_level_V - voltage_span_V * down_s,
        config.low_level_V,
        config.high_level_V,
    )

    # EasyWave 使用完整周期波形；归一化列同时给出 0~1 和 -1~1 两种常见格式。
    normalized_0_1 = (voltage_V - config.low_level_V) / voltage_span_V
    normalized_minus1_1 = 2.0 * normalized_0_1 - 1.0
    easywave_path = output_dirs["compensation"] / "easywave_up_full_cycle.csv"
    pd.DataFrame(
        {
            "index": np.arange(config.num_awg_points, dtype=int),
            "time_s": time_s,
            "voltage_V": voltage_V,
            "normalized_0_1": normalized_0_1,
            "normalized_minus1_1": normalized_minus1_1,
        }
    ).to_csv(easywave_path, index=False, encoding="utf-8-sig")

    easywave_native_path = save_easywave_native_csv(normalized_0_1, config, output_dirs)
    plain_two_column_path = save_plain_two_column_waveform_csv(time_s, normalized_0_1, config, output_dirs)
    metrics["easywave_native_points"] = float(config.num_awg_points)
    return coefficient_path, easywave_path, easywave_native_path, plain_two_column_path, metrics


def save_full_cycle_compensation(
    compensation_by_mode: dict[str, pd.DataFrame],
    config: AnalysisConfig,
    output_dirs: dict[str, Path],
) -> Path | None:
    if "up" not in compensation_by_mode or "down" not in compensation_by_mode:
        return None
    period_s = get_period_s(config)
    up_duration_s = get_nominal_half_cycle_duration_s(config)
    time_full_s = np.linspace(0.0, period_s, config.num_awg_points, endpoint=False)
    up_df = compensation_by_mode["up"]
    down_df = compensation_by_mode["down"]

    voltage_full = np.empty_like(time_full_s)
    target_delta_full = np.empty_like(time_full_s)
    target_beat_full = np.empty_like(time_full_s)
    guard_full = np.empty(time_full_s.shape, dtype=bool)
    up_mask = time_full_s < up_duration_s

    voltage_full[up_mask] = np.interp(time_full_s[up_mask], up_df["time_s"], up_df["voltage_V"])
    target_delta_full[up_mask] = np.interp(
        time_full_s[up_mask], up_df["time_s"], up_df["target_delta_nu_Hz"]
    )
    target_beat_full[up_mask] = np.interp(
        time_full_s[up_mask], up_df["time_s"], up_df["target_beat_freq_Hz"]
    )
    guard_full[up_mask] = np.interp(
        time_full_s[up_mask], up_df["time_s"], up_df["is_guard_region"].astype(float)
    ) >= 0.5

    down_time_s = time_full_s[~up_mask] - up_duration_s
    voltage_full[~up_mask] = np.interp(down_time_s, down_df["time_s"], down_df["voltage_V"])
    target_delta_full[~up_mask] = np.interp(
        down_time_s, down_df["time_s"], down_df["target_delta_nu_Hz"]
    )
    target_beat_full[~up_mask] = np.interp(
        down_time_s, down_df["time_s"], down_df["target_beat_freq_Hz"]
    )
    guard_full[~up_mask] = np.interp(
        down_time_s, down_df["time_s"], down_df["is_guard_region"].astype(float)
    ) >= 0.5

    normalized_value = (voltage_full - config.low_level_V) / (config.high_level_V - config.low_level_V)
    path = output_dirs["compensation"] / "compensation_full_cycle.csv"
    pd.DataFrame(
        {
            "time_s": time_full_s,
            "voltage_V": voltage_full,
            "normalized_value": normalized_value,
            "target_delta_nu_Hz": target_delta_full,
            "target_beat_freq_Hz": target_beat_full,
            "is_guard_region": guard_full,
        }
    ).to_csv(path, index=False, encoding="utf-8-sig")
    return path


def plot_summary(
    results: list[HalfCycleResult],
    summary: dict[str, np.ndarray],
    mode: str,
    output_dirs: dict[str, Path],
    config: AnalysisConfig,
    compensation_df: pd.DataFrame | None = None,
) -> None:
    if config.skip_figures:
        return
    figure_dir = output_dirs["figures_summary"]

    fig, axes = plt.subplots(3, 1, figsize=(10, 10), constrained_layout=True)
    for result in results:
        axes[0].plot(result.time_s * 1e9, result.beat_freq_smooth_Hz / 1e6, lw=0.6, alpha=0.45)
    axes[0].plot(summary["time_s"] * 1e9, summary["beat_median_Hz"] / 1e6, lw=1.6, color="black", label="median")
    axes[0].plot(summary["time_s"] * 1e9, summary["target_beat_freq_Hz"] / 1e6, lw=1.2, ls="--", color="tab:red", label="target")
    axes[0].set_title(f"{mode} 多组 Hilbert 拍频曲线")
    axes[0].set_xlabel("valid time (ns)")
    axes[0].set_ylabel("beat frequency (MHz)")
    set_focused_frequency_ylim(
        axes[0],
        config,
        summary["beat_median_Hz"],
        summary["target_beat_freq_Hz"],
    )
    axes[0].legend()

    axes[1].plot(summary["time_s"] * 1e9, summary["beat_std_Hz"] / 1e6, lw=1.0, color="tab:orange")
    axes[1].set_title("多组拍频标准差")
    axes[1].set_xlabel("valid time (ns)")
    axes[1].set_ylabel("std (MHz)")

    axes[2].plot(summary["time_s"] * 1e9, summary["beat_median_Hz"] / 1e6, lw=1.2, label="Hilbert median")
    axes[2].plot(summary["time_s"] * 1e9, summary["stft_ridge_median_Hz"] / 1e6, lw=1.2, label="STFT ridge median")
    axes[2].set_title("时频分析对照参考：Hilbert 中位数 vs STFT 脊线中位数")
    axes[2].set_xlabel("valid time (ns)")
    axes[2].set_ylabel("frequency (MHz)")
    set_focused_frequency_ylim(
        axes[2],
        config,
        summary["beat_median_Hz"],
        summary["stft_ridge_median_Hz"],
    )
    axes[2].legend()
    fig.savefig(figure_dir / f"summary_{mode}_beat_and_time_frequency_reference.png", dpi=config.figure_dpi)
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(10, 7), constrained_layout=True)
    axes[0].plot(summary["time_s"] * 1e9, summary["delta_nu_median_Hz"] / 1e9, lw=1.2)
    axes[0].set_title(f"{mode} 相对光频变化中位数")
    axes[0].set_xlabel("valid time (ns)")
    axes[0].set_ylabel("delta nu (GHz)")
    axes[1].plot(summary["time_s"] * 1e9, summary["delta_lambda_median_nm"], lw=1.2, color="tab:purple")
    axes[1].set_title(f"{mode} 相对波长变化中位数")
    axes[1].set_xlabel("valid time (ns)")
    axes[1].set_ylabel("delta lambda (nm)")
    fig.savefig(figure_dir / f"summary_{mode}_optical_curves.png", dpi=config.figure_dpi)
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(10, 7), constrained_layout=True)
    axes[0].plot(summary["calibration_drive_voltage_V"], summary["calibration_delta_nu_Hz"] / 1e9, lw=1.2)
    axes[0].set_title(f"{mode} 标定曲线 V - delta nu")
    axes[0].set_xlabel("drive voltage (V)")
    axes[0].set_ylabel("delta nu (GHz)")
    if compensation_df is not None:
        axes[1].plot(compensation_df["time_s"] * 1e9, compensation_df["original_ramp_voltage_V"], lw=1.0, label="original ramp")
        axes[1].plot(compensation_df["time_s"] * 1e9, compensation_df["voltage_V"], lw=1.2, label="compensation")
        axes[1].set_title(f"{mode} 原始 Ramp 与补偿电压")
        axes[1].set_xlabel("half-cycle time (ns)")
        axes[1].set_ylabel("voltage (V)")
        axes[1].legend()
    else:
        axes[1].axis("off")
    fig.savefig(figure_dir / f"summary_{mode}_calibration_compensation.png", dpi=config.figure_dpi)
    plt.close(fig)


def compute_quality_metrics(summary: dict[str, np.ndarray]) -> dict[str, float]:
    beat = summary["beat_median_Hz"]
    target = summary["target_beat_freq_Hz"]
    error = beat - target
    return {
        "beat_mean_Hz": float(np.nanmean(beat)),
        "beat_median_Hz": float(np.nanmedian(beat)),
        "beat_std_Hz": float(np.nanstd(beat)),
        "beat_max_abs_error_Hz": float(np.nanmax(np.abs(error))),
        "relative_nonlinearity": float(np.nanmax(np.abs(error)) / max(np.nanmean(target), 1.0)),
    }


def write_summary_report(
    output_dirs: dict[str, Path],
    config: AnalysisConfig,
    inspections: list[CsvInspection],
    summaries: dict[str, dict[str, np.ndarray]],
    compensation_metrics: dict[str, dict[str, float]],
    generated_files: list[Path],
) -> Path:
    report_path = output_dirs["root"] / "report_summary.txt"
    tau_s = config.group_index * config.delta_L_m / SPEED_OF_LIGHT_M_PER_S
    lines: list[str] = []
    lines.append("延时干涉拍频分析与补偿汇总报告")
    lines.append("")
    lines.append("一、关键参数")
    if config.dataset_name:
        lines.append(f"dataset_name = {config.dataset_name}")
    if config.dataset_frequency_source:
        lines.append(f"dataset_frequency_source = {config.dataset_frequency_source}")
    lines.append(f"center_wavelength_nm = {config.center_wavelength_nm}")
    lines.append(f"delta_L_m = {config.delta_L_m}")
    lines.append(f"group_index = {config.group_index}")
    lines.append(f"tau_s = {tau_s:.6e}")
    lines.append(f"mod_freq_Hz = {config.mod_freq_Hz:.6e}")
    lines.append(f"period_s = {get_period_s(config):.6e}")
    lines.append(f"T_half_s = {get_nominal_half_cycle_duration_s(config):.6e}")
    lines.append(f"compensation_iteration = {config.compensation_iteration}")
    lines.append(f"target_bandwidth_nm = {config.target_bandwidth_nm:.6e}")
    lines.append(f"measured_bandwidth_nm = {config.measured_bandwidth_nm}")
    lines.append(f"target_beat_from_bandwidth = {config.target_beat_from_bandwidth}")
    lines.append(f"normalization_high_level_V = {config.high_level_V:.6e}")
    lines.append(f"normalization_low_level_V = {config.low_level_V:.6e}")
    lines.append(f"awg_high_level_V = {config.awg_high_level_V}")
    lines.append(f"awg_low_level_V = {config.awg_low_level_V}")
    lines.append(f"awg_vpp_V = {config.awg_vpp_V}")
    lines.append(f"awg_offset_V = {config.awg_offset_V}")
    lines.append(f"analysis_mode = {config.analysis_mode}")
    lines.append(f"window_mode = {config.window_mode}")
    lines.append(f"window_select = {config.window_select}")
    lines.append(f"cycle_index = {config.cycle_index}")
    lines.append(f"cycle_reference_s = {config.cycle_reference_s:.6e}")
    lines.append(f"cycle_reference_from_data = {config.auto_cycle_reference_from_data}")
    effective_guard_time_s = get_effective_guard_time_s(get_nominal_half_cycle_duration_s(config), config)
    effective_beat_smooth_window_s = (
        config.beat_smooth_window_s
        if config.beat_smooth_window_s is not None
        else config.beat_smooth_fraction * get_nominal_half_cycle_duration_s(config)
    )
    effective_stft_window_s = (
        config.stft_window_s
        if config.stft_window_s is not None
        else config.stft_window_fraction * get_nominal_half_cycle_duration_s(config)
    )
    lines.append(f"guard_fraction = {config.guard_fraction:.6e}")
    lines.append(f"guard_time_s = {effective_guard_time_s:.6e}")
    lines.append(f"beat_smooth_fraction = {config.beat_smooth_fraction:.6e}")
    lines.append(f"beat_smooth_window_s = {effective_beat_smooth_window_s:.6e}")
    if config.manual_window_start_s is not None or config.manual_window_end_s is not None:
        lines.append(f"manual_window_start_s = {config.manual_window_start_s}")
        lines.append(f"manual_window_end_s = {config.manual_window_end_s}")
    lines.append(f"bandpass = {config.bandpass_low_Hz:.6e} - {config.bandpass_high_Hz:.6e} Hz")
    lines.append(f"raw_stft_plot_max_Hz = {config.raw_stft_plot_max_Hz:.6e}")
    lines.append("5 MHz、0.4 nm 量级扫频时拍频可能达到 800 MHz - 1 GHz，因此默认频带上限按 GHz 量级设置。")
    lines.append(
        "stft = "
        f"window_s {effective_stft_window_s:.6e}, "
        f"nperseg_override {config.stft_nperseg}, noverlap {config.stft_noverlap}, "
        f"overlap_fraction {config.stft_overlap_fraction:.3g}, "
        f"nfft {config.stft_nfft}, window {config.stft_window}, "
        f"dynamic_range {config.stft_dynamic_range_dB:.3g} dB, "
        f"vmax_percentile {config.stft_vmax_percentile:.3g}, colormap {config.stft_colormap}"
    )
    lines.append("")
    lines.append("二、输入 CSV 检查")
    lines.append(f"文件数量 = {len(inspections)}")
    if inspections:
        rates = [item.sample_rate_Hz for item in inspections]
        durations = [item.duration_s for item in inspections]
        lines.append(f"采样率范围 = {min(rates):.6e} - {max(rates):.6e} Hz")
        lines.append(f"时间长度范围 = {min(durations):.6e} - {max(durations):.6e} s")
        lines.append("详细检查表：output/data_summary/input_inspection.csv")
    lines.append("窗口选择表：output/data_summary/window_selection.csv")
    lines.append("文件质量表：output/data_summary/file_quality.csv")
    lines.append("实验记录表：output/data_summary/experiment_record.csv")
    lines.append("")
    lines.append("三、分析指标")
    for mode, summary in summaries.items():
        metrics = compute_quality_metrics(summary)
        lines.append(f"[{mode}]")
        for key, value in metrics.items():
            lines.append(f"{key} = {value:.6e}")
        try:
            beat_median_Hz = metrics["beat_median_Hz"]
            bandwidth_target_valid_Hz = estimate_target_beat_from_bandwidth(mode, config)
            bandwidth_target_full_Hz = estimate_target_beat_from_full_half_bandwidth(mode, config)
            lines.append(f"bandwidth_target_beat_valid_window_Hz = {bandwidth_target_valid_Hz:.6e}")
            lines.append(f"bandwidth_target_beat_full_half_Hz = {bandwidth_target_full_Hz:.6e}")
            lines.append(
                f"measured_to_bandwidth_target_valid_window = "
                f"{beat_median_Hz / max(bandwidth_target_valid_Hz, 1.0):.6e}"
            )
            lines.append(
                f"measured_to_bandwidth_target_full_half = "
                f"{beat_median_Hz / max(bandwidth_target_full_Hz, 1.0):.6e}"
            )
            lines.append(
                f"equivalent_bandwidth_nm_valid_window = "
                f"{config.target_bandwidth_nm * beat_median_Hz / max(bandwidth_target_valid_Hz, 1.0):.6e}"
            )
            lines.append(
                f"equivalent_bandwidth_nm_full_half = "
                f"{config.target_bandwidth_nm * beat_median_Hz / max(bandwidth_target_full_Hz, 1.0):.6e}"
            )
        except Exception as exc:
            lines.append(f"bandwidth_target_check_failed = {exc}")
        if mode in compensation_metrics:
            comp = compensation_metrics[mode]
            lines.append(f"target_beat_freq_Hz = {comp['target_beat_freq_Hz']:.6e}")
            lines.append(f"target_delta_clip_ratio = {comp['target_delta_clip_ratio']:.6e}")
            lines.append(f"voltage_clip_ratio = {comp['voltage_clip_ratio']:.6e}")
            lines.append(f"calibration_monotonic_fraction = {comp['calibration_monotonic_fraction']:.6e}")
            if "simple_fit_rmse_V" in comp:
                lines.append(f"simple_fit_rmse_V = {comp['simple_fit_rmse_V']:.6e}")
                lines.append(f"simple_fit_max_abs_error_V = {comp['simple_fit_max_abs_error_V']:.6e}")
            if "easywave_native_points" in comp:
                lines.append(f"easywave_native_points = {comp['easywave_native_points']:.0f}")
        lines.append("")
    lines.append("四、时频分析对照参考")
    lines.append("单文件图像包含 STFT 时频图、STFT 脊线与 Hilbert 瞬时拍频对照。")
    lines.append("汇总图像包含 Hilbert 中位数曲线与 STFT 脊线中位数对照。")
    lines.append("原始波形 STFT 图：output/figures_single/*_raw_waveform_stft.png")
    lines.append("单文件时频对照图：output/figures_single/*_time_frequency_reference.png")
    lines.append("汇总时频对照图：output/figures_summary/summary_*_beat_and_time_frequency_reference.png")
    lines.append("")
    lines.append("五、补偿波形导出和高低电平说明")
    lines.append("EasyWave 专用 CSV 使用信号源可读的原生格式：data length/frequency/amp/offset/phase 文件头，数据段为 xpos,value。")
    lines.append("xpos 是从 1 开始的整数点号；value=(V_comp-low_level)/(high_level-low_level)，归一化范围为 0~1。")
    lines.append("另存的 plain_two_column CSV 仅用于人工审计：time 单位为秒，normalized_voltage 为 0~1 归一化电压；该文件不作为 EasyWave 直接导入文件。")
    lines.append("如果在 EasyWave/信号源中只做线性幅度缩放和偏置平移，归一化波形的相对形状会保留，但实际扫频带宽会随 Vpp 改变。")
    lines.append("如果光源调谐、电光响应或驱动放大器存在非线性，单独调整 high/low level 会改变实际频率-时间映射，因此需要把 high/low/Vpp/offset 与实测带宽一起记录。")
    lines.append("")
    lines.append("六、警告")
    if config.warnings:
        lines.extend(f"- {warning}" for warning in config.warnings)
    else:
        lines.append("无")
    lines.append("")
    lines.append("七、主要输出文件")
    for path in generated_files:
        lines.append(str(path))
    report_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return report_path


def modes_to_process(config: AnalysisConfig) -> list[str]:
    if config.analysis_mode == "full":
        return ["up", "down"]
    return [config.analysis_mode]


def collect_csv_files(input_dir: Path, config: AnalysisConfig) -> list[Path]:
    files = sorted(input_dir.glob("*.csv"))
    if config.max_files is not None:
        files = files[: config.max_files]
    if not files:
        raise FileNotFoundError(f"未在 {input_dir} 中找到 CSV 文件")
    return files


def parse_mod_freq_from_folder_name(folder_name: str) -> float | None:
    normalized_name = folder_name.strip().lower().replace(" ", "")
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)(ghz|g|mhz|m|khz|k|hz)", normalized_name)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2)
    scale_by_unit = {
        "hz": 1.0,
        "k": 1e3,
        "khz": 1e3,
        "m": 1e6,
        "mhz": 1e6,
        "g": 1e9,
        "ghz": 1e9,
    }
    return value * scale_by_unit[unit]


def discover_input_datasets(input_dir: Path, output_dir: Path, config: AnalysisConfig) -> list[InputDataset]:
    subdir_datasets: list[InputDataset] = []
    ignored_input_subdirs = {
        "_root",
        "compensation",
        "data_single",
        "data_summary",
        "figures_single",
        "figures_summary",
        "comparison",
        "__pycache__",
    }
    for subdir in sorted([path for path in input_dir.iterdir() if path.is_dir()], key=lambda path: path.name):
        if subdir.name.lower() in ignored_input_subdirs:
            continue
        csv_files = sorted(subdir.glob("*.csv"))
        if not csv_files:
            continue
        parsed_freq_Hz = parse_mod_freq_from_folder_name(subdir.name)
        if parsed_freq_Hz is None:
            parsed_freq_Hz = config.mod_freq_Hz
            source_note = f"folder name did not contain a frequency; fallback to {config.mod_freq_Hz:.6e} Hz"
        else:
            source_note = f"frequency parsed from folder name: {parsed_freq_Hz:.6e} Hz"
        subdir_datasets.append(
            InputDataset(
                name=subdir.name,
                input_dir=subdir,
                output_dir=output_dir / subdir.name,
                mod_freq_Hz=parsed_freq_Hz,
                source_note=source_note,
            )
        )

    direct_csv_files = sorted(input_dir.glob("*.csv"))
    if subdir_datasets:
        if direct_csv_files:
            subdir_datasets.append(
                InputDataset(
                    name="_root",
                    input_dir=input_dir,
                    output_dir=output_dir / "_root",
                    mod_freq_Hz=config.mod_freq_Hz,
                    source_note="top-level CSV files; using --mod-freq value",
                )
            )
        return subdir_datasets

    if direct_csv_files:
        return [
            InputDataset(
                name=input_dir.name,
                input_dir=input_dir,
                output_dir=output_dir,
                mod_freq_Hz=config.mod_freq_Hz,
                source_note="direct CSV mode; using --mod-freq value",
            )
        ]
    raise FileNotFoundError(f"未在 {input_dir} 或其一级子文件夹中找到 CSV 文件")


def run_single_dataset_analysis(
    input_dir: Path,
    output_dir: Path,
    config: AnalysisConfig,
    dataset_name: str | None = None,
) -> Path:
    output_dirs = ensure_output_dirs(output_dir)
    files = collect_csv_files(input_dir, config)
    inspections = inspect_csv_files(files, config, output_dirs)

    results_by_mode: dict[str, list[HalfCycleResult]] = {mode: [] for mode in modes_to_process(config)}
    generated_files: list[Path] = [output_dirs["data_summary"] / "input_inspection.csv"]
    window_selection_records: list[WindowSelectionRecord] = []
    file_quality_records: list[dict[str, object]] = []
    requested_modes = modes_to_process(config)

    for path in files:
        try:
            time_s, voltage_V, _inspection = load_waveform_csv(path, config)
        except Exception as exc:
            failure_reason = f"读取 CSV 失败：{exc}"
            for mode in requested_modes:
                file_quality_records.append(failure_quality_record(path, mode, failure_reason))
            add_warning_once(config, f"{path.name} {failure_reason}")
            continue

        for mode in requested_modes:
            try:
                result = process_one_half(path, time_s, voltage_V, mode, config)
                output_path = save_single_data(result, output_dirs)
                plot_single_result(result, output_dirs, config)
            except Exception as exc:
                failure_reason = str(exc)
                file_quality_records.append(failure_quality_record(path, mode, failure_reason))
                add_warning_once(config, f"{path.name} [{mode}] 处理失败：{failure_reason}")
                continue
            results_by_mode[mode].append(result)
            window_selection_records.extend(result.window_selection_records)
            file_quality_records.append(success_quality_record(path, mode, result))
            generated_files.append(output_path)

    window_selection_path = save_window_selection_records(window_selection_records, output_dirs)
    file_quality_path = save_file_quality_records(file_quality_records, output_dirs)
    generated_files.extend([window_selection_path, file_quality_path])

    summaries: dict[str, dict[str, np.ndarray]] = {}
    compensation_metrics: dict[str, dict[str, float]] = {}
    compensation_tables: dict[str, pd.DataFrame] = {}
    for mode, results in results_by_mode.items():
        if not results:
            add_warning_once(config, f"{mode} 没有成功处理的文件，跳过该模式汇总和补偿输出。")
            continue
        try:
            summary = compute_summary(results, mode, config)
            save_summary_data(summary, mode, output_dirs)
            save_calibration(summary, mode, config, output_dirs)
            comp_path, metrics = save_compensation(summary, mode, config, output_dirs)
            compensation_df = pd.read_csv(comp_path)
        except Exception as exc:
            add_warning_once(config, f"{mode} 汇总或补偿输出失败：{exc}")
            continue
        if mode == "up":
            try:
                (
                    function_path,
                    easywave_path,
                    easywave_native_path,
                    plain_two_column_path,
                    function_metrics,
                ) = save_simple_up_function_and_easywave(
                    compensation_df,
                    config,
                    output_dirs,
                )
                metrics.update(
                    {
                        "simple_fit_rmse_V": function_metrics["fit_rmse_V"],
                        "simple_fit_max_abs_error_V": function_metrics["fit_max_abs_error_V"],
                    }
                )
                generated_files.extend([function_path, easywave_path, easywave_native_path, plain_two_column_path])
            except Exception as exc:
                add_warning_once(config, f"{mode} 简化补偿函数输出失败：{exc}")
        compensation_tables[mode] = compensation_df
        compensation_metrics[mode] = metrics
        summaries[mode] = summary
        generated_files.extend(
            [
                output_dirs["data_summary"] / f"batch_statistics_{mode}.csv",
                output_dirs["data_summary"] / f"calibration_{mode}.csv",
                comp_path,
            ]
        )
        try:
            plot_summary(results, summary, mode, output_dirs, config, compensation_df)
        except Exception as exc:
            add_warning_once(config, f"{mode} 汇总图输出失败：{exc}")

    try:
        full_path = save_full_cycle_compensation(compensation_tables, config, output_dirs)
        if full_path is not None:
            generated_files.append(full_path)
    except Exception as exc:
        add_warning_once(config, f"完整周期补偿输出失败：{exc}")

    experiment_record_path = save_experiment_record(files, config, output_dirs, generated_files)
    generated_files.append(experiment_record_path)

    report_path = write_summary_report(
        output_dirs,
        config,
        inspections,
        summaries,
        compensation_metrics,
        generated_files,
    )
    generated_files.append(report_path)

    dataset_prefix = f"[{dataset_name}] " if dataset_name else ""
    print(f"{dataset_prefix}分析完成")
    print(f"{dataset_prefix}调制频率：{config.mod_freq_Hz:.6e} Hz")
    print(f"{dataset_prefix}输入文件数：{len(files)}")
    print(f"{dataset_prefix}输出目录：{output_dir}")
    print(f"{dataset_prefix}汇总报告：{report_path}")
    return report_path


def comparison_label(dataset_name: str) -> str:
    if "0604pm" in dataset_name.lower().replace(" ", ""):
        return f"{dataset_name} 新格式测试"
    iteration = infer_compensation_iteration_from_name(dataset_name)
    if iteration == 0:
        return f"{dataset_name} 原始"
    return f"{dataset_name} iter{iteration}"


def downsample_for_plot(time_s: np.ndarray, values: np.ndarray, max_points: int = 6000) -> tuple[np.ndarray, np.ndarray]:
    if time_s.size <= max_points:
        return time_s, values
    step = int(math.ceil(time_s.size / max_points))
    return time_s[::step], values[::step]


def load_representative_waveform(dataset: InputDataset, config: AnalysisConfig) -> tuple[Path, np.ndarray, np.ndarray, CsvInspection]:
    files = collect_csv_files(dataset.input_dir, config)
    path = files[0]
    time_s, voltage_V, inspection = load_waveform_csv(path, config)
    return path, time_s, voltage_V, inspection


def load_comparison_metric_record(dataset: InputDataset, mode: str) -> dict[str, object] | None:
    summary_path = dataset.output_dir / "data_summary" / f"batch_statistics_{mode}.csv"
    if not summary_path.exists():
        return None
    summary_df = pd.read_csv(summary_path)
    beat_Hz = summary_df["beat_median_Hz"].to_numpy(dtype=float)
    stft_ridge_Hz = summary_df.get("stft_ridge_median_Hz", pd.Series(np.full(beat_Hz.shape, np.nan))).to_numpy(dtype=float)
    target_Hz = summary_df.get("target_beat_freq_Hz", pd.Series(np.full(beat_Hz.shape, np.nan))).to_numpy(dtype=float)
    finite_mask = np.isfinite(beat_Hz)
    if not np.any(finite_mask):
        return None
    beat_valid_Hz = beat_Hz[finite_mask]
    target_valid_Hz = target_Hz[finite_mask]
    target_for_error_Hz = target_valid_Hz if np.any(np.isfinite(target_valid_Hz)) else np.full(beat_valid_Hz.shape, np.nanmedian(beat_valid_Hz))
    error_Hz = beat_valid_Hz - target_for_error_Hz
    beat_median_Hz = float(np.nanmedian(beat_valid_Hz))
    beat_std_Hz = float(np.nanstd(beat_valid_Hz))
    beat_p95_p5_Hz = float(np.nanpercentile(beat_valid_Hz, 95) - np.nanpercentile(beat_valid_Hz, 5))
    stft_valid_Hz = stft_ridge_Hz[np.isfinite(stft_ridge_Hz)]
    if stft_valid_Hz.size:
        stft_ridge_median_Hz = float(np.nanmedian(stft_valid_Hz))
        stft_ridge_std_Hz = float(np.nanstd(stft_valid_Hz))
        stft_ridge_p95_p5_Hz = float(np.nanpercentile(stft_valid_Hz, 95) - np.nanpercentile(stft_valid_Hz, 5))
        stft_flatness_std_over_median = stft_ridge_std_Hz / max(abs(stft_ridge_median_Hz), 1.0)
        stft_flatness_p95_p5_over_median = stft_ridge_p95_p5_Hz / max(abs(stft_ridge_median_Hz), 1.0)
    else:
        stft_ridge_median_Hz = np.nan
        stft_ridge_std_Hz = np.nan
        stft_ridge_p95_p5_Hz = np.nan
        stft_flatness_std_over_median = np.nan
        stft_flatness_p95_p5_over_median = np.nan
    return {
        "dataset_name": dataset.name,
        "label": comparison_label(dataset.name),
        "mode": mode,
        "compensation_iteration": infer_compensation_iteration_from_name(dataset.name),
        "input_dir": str(dataset.input_dir),
        "output_dir": str(dataset.output_dir),
        "mod_freq_Hz": dataset.mod_freq_Hz,
        "beat_mean_Hz": float(np.nanmean(beat_valid_Hz)),
        "beat_median_Hz": beat_median_Hz,
        "beat_std_Hz": beat_std_Hz,
        "beat_p95_p5_Hz": beat_p95_p5_Hz,
        "flatness_std_over_median": beat_std_Hz / max(abs(beat_median_Hz), 1.0),
        "flatness_p95_p5_over_median": beat_p95_p5_Hz / max(abs(beat_median_Hz), 1.0),
        "stft_ridge_median_Hz": stft_ridge_median_Hz,
        "stft_ridge_std_Hz": stft_ridge_std_Hz,
        "stft_ridge_p95_p5_Hz": stft_ridge_p95_p5_Hz,
        "stft_flatness_std_over_median": stft_flatness_std_over_median,
        "stft_flatness_p95_p5_over_median": stft_flatness_p95_p5_over_median,
        "beat_max_abs_error_Hz": float(np.nanmax(np.abs(error_Hz))),
        "relative_nonlinearity": float(np.nanmax(np.abs(error_Hz)) / max(abs(float(np.nanmean(target_for_error_Hz))), 1.0)),
    }


def describe_metric_change(new_value: float, old_value: float) -> str:
    if not np.isfinite(new_value) or not np.isfinite(old_value) or old_value == 0:
        return "无法判断"
    change = (new_value - old_value) / abs(old_value)
    if change < -0.05:
        return f"改善 {abs(change) * 100:.1f}%"
    if change > 0.05:
        return f"变差 {change * 100:.1f}%"
    return f"基本持平 {change * 100:.1f}%"


def write_comparison_report(
    comparison_dir: Path,
    mode: str,
    metric_records: list[dict[str, object]],
    generated_files: list[Path],
) -> Path:
    report_path = comparison_dir / f"comparison_{mode}_report.txt"
    lines = [f"0604 多组 5 MHz 数据补偿效果对比报告 [{mode}]", ""]
    if metric_records:
        lines.append("一、拍频稳定性/平坦度指标")
        lines.append(f"Hilbert 平坦度来自 batch_statistics_{mode}.csv 中 beat_median_Hz 随时间的 std/median。")
        lines.append("STFT 平坦度来自同一表中 stft_ridge_median_Hz 随时间的 std/median。")
        for record in metric_records:
            lines.append(
                f"[{record['label']}] beat_median={record['beat_median_Hz']:.6e} Hz, "
                f"beat_std={record['beat_std_Hz']:.6e} Hz, "
                f"std/median={record['flatness_std_over_median']:.6e}, "
                f"p95-p5/median={record['flatness_p95_p5_over_median']:.6e}, "
                f"relative_nonlinearity={record['relative_nonlinearity']:.6e}; "
                f"stft_ridge_median={record['stft_ridge_median_Hz']:.6e} Hz, "
                f"stft_std/median={record['stft_flatness_std_over_median']:.6e}"
            )
        lines.append("")

        by_iteration = {int(record["compensation_iteration"]): record for record in metric_records}
        raw_record = by_iteration.get(0)
        iter1_record = by_iteration.get(1)
        iter2_record = by_iteration.get(2)
        lines.append("二、补偿效果判断（默认按 Hilbert std/median 判断）")
        if raw_record and iter1_record:
            lines.append(
                "一次补偿相对原始："
                + describe_metric_change(
                    float(iter1_record["flatness_std_over_median"]),
                    float(raw_record["flatness_std_over_median"]),
                )
                + "（按 std/median 判断）"
            )
        if raw_record and iter2_record:
            lines.append(
                "二次补偿相对原始："
                + describe_metric_change(
                    float(iter2_record["flatness_std_over_median"]),
                    float(raw_record["flatness_std_over_median"]),
                )
                + "（按 std/median 判断）"
            )
        if iter1_record and iter2_record:
            lines.append(
                "二次补偿相对一次补偿："
                + describe_metric_change(
                    float(iter2_record["flatness_std_over_median"]),
                    float(iter1_record["flatness_std_over_median"]),
                )
                + "（按 std/median 判断）"
            )
        lines.append("")
        lines.append("STFT 脊线平坦度补充判断")
        if raw_record and iter1_record:
            lines.append(
                "一次补偿相对原始："
                + describe_metric_change(
                    float(iter1_record["stft_flatness_std_over_median"]),
                    float(raw_record["stft_flatness_std_over_median"]),
                )
                + "（按 STFT ridge std/median 判断）"
            )
        if raw_record and iter2_record:
            lines.append(
                "二次补偿相对原始："
                + describe_metric_change(
                    float(iter2_record["stft_flatness_std_over_median"]),
                    float(raw_record["stft_flatness_std_over_median"]),
                )
                + "（按 STFT ridge std/median 判断）"
            )
        if iter1_record and iter2_record:
            lines.append(
                "二次补偿相对一次补偿："
                + describe_metric_change(
                    float(iter2_record["stft_flatness_std_over_median"]),
                    float(iter1_record["stft_flatness_std_over_median"]),
                )
                + "（按 STFT ridge std/median 判断）"
            )
        lines.append("")
    else:
        lines.append("未能读取三组数据的 batch_statistics_up.csv，无法计算平坦度指标。")
        lines.append("")

    lines.append("三、当前补偿效果不明显时的优先排查原因")
    lines.append("1. 如果 EasyWave/信号源只做线性 Vpp 和 offset 调整，归一化波形形状保留，但扫频带宽会改变。")
    lines.append("2. 如果光源、调制器或驱动放大器存在非线性，高低电平调整会改变频率-时间映射，不能只看归一化形状。")
    lines.append("3. 旧版固定理论窗口可能在 5 MHz 数据中选错半周期或有效点不足，新版默认自动选择稳定半周期。")
    lines.append("4. 若目标是 0.4 nm 带宽，应把实测 high/low/Vpp/offset 和光谱仪带宽记录到 experiment_record.csv，再决定是否启用 --target-beat-from-bandwidth。")
    lines.append("5. 增强版 STFT 对比图使用更高重叠和更小颜色动态范围，并隐藏贴近带通边界的伪脊线，仅用于看主脊线是否水平，不改变补偿计算。")
    lines.append("")
    lines.append("四、生成文件")
    for path in generated_files:
        lines.append(str(path))
    report_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return report_path


def run_cross_dataset_comparison(output_dir: Path, datasets: list[InputDataset], config: AnalysisConfig, mode: str) -> list[Path]:
    if len(datasets) < 2:
        return []
    output_dirs = ensure_output_dirs(output_dir)
    comparison_dir = output_dir / "comparison"
    comparison_dir.mkdir(parents=True, exist_ok=True)
    generated_files: list[Path] = []
    metric_records: list[dict[str, object]] = []

    ordered_datasets = sorted(
        datasets,
        key=lambda dataset: (infer_compensation_iteration_from_name(dataset.name), dataset.name.lower()),
    )

    fig_time, ax_time = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    fig_fft, ax_fft = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    fig_beat, ax_beat = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    fig_stft, axes_stft = plt.subplots(len(ordered_datasets), 1, figsize=(10, 3.2 * len(ordered_datasets)), constrained_layout=True)
    if len(ordered_datasets) == 1:
        axes_stft = np.array([axes_stft])

    for axis, dataset in zip(np.asarray(axes_stft).reshape(-1), ordered_datasets):
        dataset_iteration = (
            config.compensation_iteration
            if config.compensation_iteration is not None
            else infer_compensation_iteration_from_name(dataset.name)
        )
        dataset_config = replace(
            config,
            mod_freq_Hz=dataset.mod_freq_Hz,
            dataset_name=dataset.name,
            dataset_frequency_source=dataset.source_note,
            compensation_iteration=dataset_iteration,
        )
        comparison_config = replace(
            dataset_config,
            stft_nperseg=config.comparison_stft_nperseg,
            stft_noverlap=config.comparison_stft_noverlap,
            stft_nfft=config.comparison_stft_nfft,
            stft_dynamic_range_dB=config.comparison_stft_dynamic_range_dB,
            stft_vmax_percentile=config.comparison_stft_vmax_percentile,
            stft_colormap=config.comparison_stft_colormap,
            stft_ridge_smooth_bins=max(dataset_config.stft_ridge_smooth_bins, 31),
        )
        label = comparison_label(dataset.name)
        try:
            waveform_path, time_s, voltage_V, inspection = load_representative_waveform(dataset, dataset_config)
            relative_time_s = time_s - time_s[0]
            plot_time_s, plot_voltage_V = downsample_for_plot(relative_time_s, voltage_V)
            ax_time.plot(plot_time_s * 1e9, plot_voltage_V, lw=0.9, label=f"{label}: {waveform_path.name}")

            freqs_Hz, spectrum = compute_fft_spectrum(voltage_V, inspection.sample_rate_Hz)
            freq_mask = freqs_Hz <= config.raw_stft_plot_max_Hz
            ax_fft.plot(freqs_Hz[freq_mask] / 1e6, spectrum[freq_mask], lw=1.0, label=label)

            result = process_one_half(waveform_path, time_s, voltage_V, mode, comparison_config)
            power_db, vmin, vmax = stft_power_to_plot_db(result.stft_power, comparison_config)
            target_line_Hz = (
                comparison_config.target_beat_freq_Hz
                if comparison_config.target_beat_freq_Hz is not None
                else float(np.nanmedian(result.beat_freq_smooth_Hz))
            )
            focus_half_span_Hz = max(60.0e6, 0.60 * target_line_Hz)
            focus_low_Hz = max(0.0, comparison_config.bandpass_low_Hz * 0.50, target_line_Hz - focus_half_span_Hz)
            focus_high_Hz = min(
                comparison_config.raw_stft_plot_max_Hz,
                comparison_config.bandpass_high_Hz * 1.05,
                target_line_Hz + focus_half_span_Hz,
            )
            stft_freq_mask = (result.stft_freq_Hz >= focus_low_Hz) & (result.stft_freq_Hz <= focus_high_Hz)
            axis.pcolormesh(
                result.stft_time_s * 1e9,
                result.stft_freq_Hz[stft_freq_mask] / 1e6,
                power_db[stft_freq_mask, :],
                shading="auto",
                cmap=comparison_config.stft_colormap,
                vmin=vmin,
                vmax=vmax,
            )
            ridge_plot_Hz = result.stft_ridge_Hz.copy()
            edge_margin_Hz = max(2.0e6, 0.02 * (comparison_config.bandpass_high_Hz - comparison_config.bandpass_low_Hz))
            edge_like_mask = (
                (ridge_plot_Hz <= comparison_config.bandpass_low_Hz + edge_margin_Hz)
                | (ridge_plot_Hz >= comparison_config.bandpass_high_Hz - edge_margin_Hz)
            )
            ridge_plot_Hz[edge_like_mask] = np.nan
            axis.plot(result.stft_time_s * 1e9, ridge_plot_Hz / 1e6, color="white", lw=1.6, label="STFT ridge")
            axis.plot(result.time_s * 1e9, result.beat_freq_smooth_Hz / 1e6, color="#00e5ff", lw=1.0, alpha=0.95, label="Hilbert")
            axis.axhline(target_line_Hz / 1e6, color="white", lw=1.0, ls="--", alpha=0.75, label="target/median")
            axis.set_ylim(focus_low_Hz / 1e6, focus_high_Hz / 1e6)
            axis.set_title(
                f"{label} {mode} enhanced STFT: {waveform_path.name} "
                f"(nperseg={comparison_config.stft_nperseg}, noverlap={comparison_config.stft_noverlap}, "
                f"range={comparison_config.stft_dynamic_range_dB:g} dB)"
            )
            axis.set_xlabel("time (ns)")
            axis.set_ylabel("frequency (MHz)")
            axis.legend(loc="upper right", fontsize=8)
        except Exception as exc:
            add_warning_once(config, f"{dataset.name} 对比图生成失败：{exc}")
            axis.text(0.5, 0.5, f"{label}\nSTFT failed: {exc}", ha="center", va="center", transform=axis.transAxes)
            axis.set_axis_off()

        metric_record = load_comparison_metric_record(dataset, mode)
        if metric_record is not None:
            metric_records.append(metric_record)
            summary_df = pd.read_csv(dataset.output_dir / "data_summary" / f"batch_statistics_{mode}.csv")
            ax_beat.plot(summary_df["time_s"] * 1e9, summary_df["beat_median_Hz"] / 1e6, lw=1.1, label=label)

    ax_time.set_title(f"多组数据时域波形对比（每组首个 CSV，{mode} 验证）")
    ax_time.set_xlabel("relative time (ns)")
    ax_time.set_ylabel("voltage (V)")
    ax_time.legend()
    time_path = comparison_dir / f"comparison_{mode}_time_domain.png"
    fig_time.savefig(time_path, dpi=config.figure_dpi)
    plt.close(fig_time)
    generated_files.append(time_path)

    ax_fft.set_title(f"多组数据 FFT 频谱对比（每组首个 CSV，{mode} 验证）")
    ax_fft.set_xlabel("frequency (MHz)")
    ax_fft.set_ylabel("normalized amplitude")
    ax_fft.legend()
    fft_path = comparison_dir / f"comparison_{mode}_fft.png"
    fig_fft.savefig(fft_path, dpi=config.figure_dpi)
    plt.close(fig_fft)
    generated_files.append(fft_path)

    ax_beat.set_title(f"多组数据拍频平坦度对比（{mode} 半周期汇总中位数）")
    ax_beat.set_xlabel("valid time (ns)")
    ax_beat.set_ylabel("beat frequency (MHz)")
    ax_beat.legend()
    beat_path = comparison_dir / f"comparison_{mode}_beat_flatness.png"
    fig_beat.savefig(beat_path, dpi=config.figure_dpi)
    plt.close(fig_beat)
    generated_files.append(beat_path)

    stft_path = comparison_dir / f"comparison_{mode}_stft.png"
    fig_stft.savefig(stft_path, dpi=config.figure_dpi)
    plt.close(fig_stft)
    generated_files.append(stft_path)

    metrics_path = comparison_dir / f"comparison_{mode}_metrics.csv"
    pd.DataFrame(metric_records).to_csv(metrics_path, index=False, encoding="utf-8-sig")
    generated_files.append(metrics_path)
    report_path = write_comparison_report(comparison_dir, mode, metric_records, generated_files)
    generated_files.append(report_path)
    return generated_files


def write_multi_dataset_index(output_dir: Path, datasets: list[InputDataset], reports: list[Path]) -> Path:
    index_path = output_dir / "report_all_datasets.txt"
    lines = ["多数据集批量分析索引", ""]
    for dataset, report_path in zip(datasets, reports):
        lines.append(f"[{dataset.name}]")
        lines.append(f"input_dir = {dataset.input_dir}")
        lines.append(f"output_dir = {dataset.output_dir}")
        lines.append(f"mod_freq_Hz = {dataset.mod_freq_Hz:.6e}")
        lines.append(f"frequency_source = {dataset.source_note}")
        lines.append(f"report = {report_path}")
        legacy_easywave_path = dataset.output_dir / "compensation" / "easywave_up_full_cycle.csv"
        if legacy_easywave_path.exists():
            lines.append(f"legacy_easywave = {legacy_easywave_path}")
        easywave_matches = sorted((dataset.output_dir / "compensation").glob("*_easywave.csv"))
        if easywave_matches:
            lines.append(f"easywave_native = {easywave_matches[0]}")
        plain_matches = sorted((dataset.output_dir / "compensation").glob("*_plain_two_column.csv"))
        if plain_matches:
            lines.append(f"plain_two_column = {plain_matches[0]}")
        lines.append("")
    index_path.write_text("\n".join(lines), encoding="utf-8-sig")
    return index_path


def run_analysis(input_dir: Path, output_dir: Path, config: AnalysisConfig) -> None:
    datasets = discover_input_datasets(input_dir, output_dir, config)
    if len(datasets) == 1 and datasets[0].output_dir == output_dir:
        dataset_iteration = (
            config.compensation_iteration
            if config.compensation_iteration is not None
            else infer_compensation_iteration_from_name(datasets[0].name)
        )
        dataset_config = replace(
            config,
            mod_freq_Hz=datasets[0].mod_freq_Hz,
            dataset_name=datasets[0].name,
            dataset_frequency_source=datasets[0].source_note,
            compensation_iteration=dataset_iteration,
        )
        run_single_dataset_analysis(datasets[0].input_dir, datasets[0].output_dir, dataset_config)
        return

    output_dir.mkdir(parents=True, exist_ok=True)
    reports: list[Path] = []
    print(f"发现 {len(datasets)} 个数据集，将分别处理：")
    for dataset in datasets:
        print(f"- {dataset.name}: {dataset.mod_freq_Hz:.6e} Hz -> {dataset.output_dir}")
    for dataset in datasets:
        dataset_iteration = (
            config.compensation_iteration
            if config.compensation_iteration is not None
            else infer_compensation_iteration_from_name(dataset.name)
        )
        dataset_config = replace(
            config,
            mod_freq_Hz=dataset.mod_freq_Hz,
            dataset_name=dataset.name,
            dataset_frequency_source=dataset.source_note,
            compensation_iteration=dataset_iteration,
        )
        dataset_config.warnings = []
        report_path = run_single_dataset_analysis(
            dataset.input_dir,
            dataset.output_dir,
            dataset_config,
            dataset.name,
        )
        reports.append(report_path)
    index_path = write_multi_dataset_index(output_dir, datasets, reports)
    all_comparison_files: list[Path] = []
    for mode in modes_to_process(config):
        all_comparison_files.extend(run_cross_dataset_comparison(output_dir, datasets, config, mode))
    if all_comparison_files:
        print("三组/多组数据对比输出：")
        for path in all_comparison_files:
            print(f"- {path}")
    print(f"全部数据集处理完成，索引报告：{index_path}")


def main() -> None:
    args = parse_args()
    config = build_config(args)
    input_dir = Path(args.input)
    output_dir = Path(args.output)
    run_analysis(input_dir, output_dir, config)


if __name__ == "__main__":
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        main()
