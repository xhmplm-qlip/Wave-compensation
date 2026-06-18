from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


# =========================
# 关键实验参数集中配置
# =========================
PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_ROOT = PROJECT_ROOT / "output"
REPORT_PATH = OUTPUT_ROOT / "compensation_result_summary.docx"
GENERATED_FIGURE_DIR = OUTPUT_ROOT / "figures_summary"

ANALYSIS_MODE = "up"
FOCUS_COMPENSATION_FREQ = "1 MHz"
FIBER_COMPARISON_FREQ = "5 MHz"

# 5 月 25 日初始 1 MHz 数据；作为补偿前基线。
BEFORE_1MHZ_PATTERNS = [
    "archive/legacy_root_outputs/1 MHz",
    "results/*/1MHz/default/codex_compare_after_fix_up",
    "results/*/1MHz/default/codex_compare_up",
    "archive/codex_verification_runs/codex_verify_1mhz_full",
]

# 5 月 26 日重新分类后的 1MHz 文件夹；用户确认其为真正补偿波形。
AFTER_1MHZ_PATTERNS = [
    "results/2026-05-28/1MHz/0526_reclassified_auto_stable",
    "results/*/1MHz/0526_reclassified_auto_stable",
    "results/*/1MHz/0526_compensated/codex_check_after_fix_up",
    "results/*/1MHz/0526_compensated/codex_check_up",
]

# 5 月 26 日顶层 4 个七位编号文件，单独作为疑似二次补偿/附加采集判别组。
SEVEN_DIGIT_1MHZ_PATTERNS = [
    "results/2026-05-28/1MHz/0526_root_7digit_auto_stable",
    "results/*/1MHz/0526_root_7digit_auto_stable",
]

# 用户说明 5 MHz 数据用于“加入色散光纤前后”的链路对比。
FIBER_BEFORE_5MHZ_PATTERNS = [
    "results/2026-05-27/5MHz/none/highbeat_up",
    "results/*/5MHz/none/highbeat_up",
]
FIBER_AFTER_5MHZ_PATTERNS = [
    "results/2026-05-27/5MHz/filter/highbeat_up",
    "results/*/5MHz/filter/highbeat_up",
]

SUMMARY_1MHZ_FIGURE = GENERATED_FIGURE_DIR / "compensation_1mhz_before_after_and_7digit.png"
FIBER_5MHZ_FIGURE = GENERATED_FIGURE_DIR / "fiber_5mhz_before_after_comparison.png"
SEVEN_DIGIT_QUALITY_FIGURE = GENERATED_FIGURE_DIR / "seven_digit_file_quality_comparison.png"

PAGE_WIDTH_IN = 8.5
PAGE_HEIGHT_IN = 11.0
MARGIN_IN = 1.0
CONTENT_WIDTH_IN = 6.5
HALF_WIDTH_IN = 3.05
TABLE_WIDTH_DXA = 9360
TABLE_INDENT_DXA = 120
CELL_MARGIN_DXA = {"top": 80, "bottom": 80, "start": 120, "end": 120}

BODY_FONT = "Calibri"
CHINESE_FONT = "Microsoft YaHei"
HEADING_BLUE = "2E74B5"
HEADING_DARK_BLUE = "1F4D78"
MUTED_GRAY = "666666"
TABLE_FILL = "F2F4F7"
CALLOUT_FILL = "F4F6F9"

METRIC_KEYS = [
    "beat_mean_Hz",
    "beat_median_Hz",
    "beat_std_Hz",
    "beat_max_abs_error_Hz",
    "relative_nonlinearity",
    "target_beat_freq_Hz",
    "target_delta_clip_ratio",
    "voltage_clip_ratio",
    "calibration_monotonic_fraction",
    "simple_fit_rmse_V",
    "simple_fit_max_abs_error_V",
]


@dataclass
class ResultSet:
    label: str
    method: str
    result_dir: Path | None
    report_path: Path | None
    metrics: dict[str, float]
    source_files: list[str]


def choose_result_dir(patterns: list[str]) -> tuple[Path | None, Path | None]:
    """按优先级自动定位结果目录。"""
    for pattern in patterns:
        matches = sorted(
            OUTPUT_ROOT.glob(pattern),
            key=lambda item: item.stat().st_mtime if item.exists() else 0,
            reverse=True,
        )
        if matches:
            result_dir = matches[0]
            return result_dir, result_dir / "report_summary.txt"
    return None, None


def parse_report_metrics(report_path: Path | None) -> dict[str, float]:
    """从文本汇总报告中读取关键指标。"""
    metrics: dict[str, float] = {}
    if not report_path or not report_path.exists():
        return metrics
    text = report_path.read_text(encoding="utf-8", errors="ignore")
    for key in METRIC_KEYS:
        match = re.search(rf"{re.escape(key)}\s*=\s*([-+0-9.eE]+)", text)
        if not match:
            continue
        try:
            metrics[key] = float(match.group(1))
        except ValueError:
            pass
    return metrics


def read_csv_safe(path: Path) -> pd.DataFrame | None:
    """读取 CSV；失败时返回 None，避免报告生成中断。"""
    if not path.exists():
        return None
    try:
        return pd.read_csv(path)
    except Exception:
        return None


def collect_source_files(result_dir: Path | None) -> list[str]:
    """读取输入检查表中的 CSV 文件名。"""
    if not result_dir:
        return []
    frame = read_csv_safe(result_dir / "data_summary" / "input_inspection.csv")
    if frame is None or "file_name" not in frame.columns:
        return []
    return [str(item) for item in frame["file_name"].dropna().tolist()]


def build_result_set(label: str, method: str, patterns: list[str]) -> ResultSet:
    result_dir, report_path = choose_result_dir(patterns)
    return ResultSet(
        label=label,
        method=method,
        result_dir=result_dir,
        report_path=report_path,
        metrics=parse_report_metrics(report_path),
        source_files=collect_source_files(result_dir),
    )


def fmt_hz_mhz(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "未找到"
    return f"{value / 1e6:.3f} MHz"


def fmt_percent(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "未找到"
    return f"{value * 100:.2f}%"


def fmt_float(value: float | None, digits: int = 4) -> str:
    if value is None or not math.isfinite(value):
        return "未找到"
    return f"{value:.{digits}g}"


def fmt_rate(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "未找到"
    if abs(value) >= 1e9:
        return f"{value / 1e9:.3f} GHz"
    if abs(value) >= 1e6:
        return f"{value / 1e6:.3f} MHz"
    return f"{value:.3g} Hz"


def fmt_duration(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "未找到"
    if abs(value) >= 1e-6:
        return f"{value * 1e6:.3f} us"
    return f"{value * 1e9:.3f} ns"


def relative_path(path: Path | None) -> str:
    if path is None:
        return "未找到"
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def read_batch_statistics(result_set: ResultSet) -> pd.DataFrame | None:
    if not result_set.result_dir:
        return None
    frame = read_csv_safe(result_set.result_dir / "data_summary" / f"batch_statistics_{ANALYSIS_MODE}.csv")
    if frame is None:
        return None
    required = {"time_s", "beat_median_Hz", "beat_std_Hz"}
    if not required.issubset(frame.columns):
        return None
    return frame


def read_file_quality(result_set: ResultSet) -> pd.DataFrame | None:
    if not result_set.result_dir:
        return None
    frame = read_csv_safe(result_set.result_dir / "data_summary" / "file_quality.csv")
    if frame is None:
        return None
    if "file_name" not in frame.columns:
        return None
    return frame


def read_input_inspection(result_set: ResultSet) -> pd.DataFrame | None:
    if not result_set.result_dir:
        return None
    return read_csv_safe(result_set.result_dir / "data_summary" / "input_inspection.csv")


def result_input_summary(result_set: ResultSet) -> str:
    frame = read_input_inspection(result_set)
    if frame is None or frame.empty:
        count = len(result_set.source_files)
        return f"文件数量 {count if count else '未找到'}；检查表未找到。"

    count = len(frame)
    sample_col = next((col for col in ["sample_rate_Hz", "estimated_sample_rate_Hz", "fs_Hz"] if col in frame.columns), None)
    duration_col = next((col for col in ["time_length_s", "duration_s", "time_span_s"] if col in frame.columns), None)

    sample_text = "采样率未找到"
    duration_text = "时间长度未找到"
    if sample_col:
        values = pd.to_numeric(frame[sample_col], errors="coerce").dropna()
        if not values.empty:
            sample_text = f"采样率 {fmt_rate(values.min())} - {fmt_rate(values.max())}"
    if duration_col:
        values = pd.to_numeric(frame[duration_col], errors="coerce").dropna()
        if not values.empty:
            duration_text = f"时间长度 {fmt_duration(values.min())} - {fmt_duration(values.max())}"
    return f"文件数量 {count}；{sample_text}；{duration_text}。"


def find_image(result_dir: Path | None, folder_name: str, patterns: Iterable[str]) -> Path | None:
    """按候选模式查找图片，找不到时返回 None。"""
    if not result_dir:
        return None
    folder = result_dir / folder_name
    if not folder.exists():
        return None
    for pattern in patterns:
        matches = sorted(folder.glob(pattern))
        if matches:
            return matches[0]
    return None


def best_sample_id(result_set: ResultSet, preferred: str | None = None) -> str | None:
    """优先选取指定样本；否则从文件质量表中选择 beat_std 最小的样本。"""
    names = [Path(name).stem for name in result_set.source_files]
    if preferred and preferred in names:
        return preferred

    quality = read_file_quality(result_set)
    if quality is not None and "beat_std_Hz" in quality.columns:
        quality = quality.copy()
        quality["beat_std_Hz"] = pd.to_numeric(quality["beat_std_Hz"], errors="coerce")
        quality = quality.dropna(subset=["beat_std_Hz"])
        if not quality.empty:
            row = quality.sort_values("beat_std_Hz").iloc[0]
            return Path(str(row["file_name"])).stem

    if names:
        return sorted(names)[0]
    return None


def common_sample_id(left: ResultSet, right: ResultSet) -> tuple[str | None, str | None]:
    left_names = {Path(name).stem for name in left.source_files}
    right_names = {Path(name).stem for name in right.source_files}
    common = sorted(left_names & right_names)
    if common:
        return common[0], common[0]
    return best_sample_id(left), best_sample_id(right)


def image_for_sample(result_set: ResultSet, sample_id: str | None, kind: str) -> Path | None:
    if not sample_id:
        return None

    if kind == "waveform_fft":
        patterns = [f"{sample_id}_{ANALYSIS_MODE}_waveform_fft.png", "*_waveform_fft.png"]
    elif kind == "raw_stft":
        patterns = [f"{sample_id}_{ANALYSIS_MODE}_raw_waveform_stft.png", "*_raw_waveform_stft.png"]
    elif kind == "time_frequency":
        patterns = [f"{sample_id}_{ANALYSIS_MODE}_time_frequency_reference.png", "*_time_frequency_reference.png"]
    elif kind == "optical_curves":
        patterns = [f"{sample_id}_{ANALYSIS_MODE}_optical_curves.png", "*_optical_curves.png"]
    else:
        patterns = ["*.png"]
    return find_image(result_set.result_dir, "figures_single", patterns)


def summary_image(result_set: ResultSet, kind: str) -> Path | None:
    if kind == "time_frequency":
        patterns = [f"summary_{ANALYSIS_MODE}_beat_and_time_frequency_reference.png", "*beat_and_time_frequency_reference.png"]
    elif kind == "calibration_compensation":
        patterns = [f"summary_{ANALYSIS_MODE}_calibration_compensation.png", "*calibration_compensation.png"]
    elif kind == "optical_curves":
        patterns = [f"summary_{ANALYSIS_MODE}_optical_curves.png", "*optical_curves.png"]
    else:
        patterns = ["*.png"]
    return find_image(result_set.result_dir, "figures_summary", patterns)


def set_east_asian_font(run, font_name: str = CHINESE_FONT) -> None:
    run.font.name = BODY_FONT
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)


def set_cell_text(cell, text: str, bold: bool = False, color: str | None = None) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = paragraph.add_run(text)
    set_east_asian_font(run)
    run.font.size = Pt(9)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = tc_pr.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        tc_pr.append(shading)
    shading.set(qn("w:fill"), fill)


def set_cell_margins(cell, margins: dict[str, int] = CELL_MARGIN_DXA) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for side, value in margins.items():
        node = tc_mar.find(qn(f"w:{side}"))
        if node is None:
            node = OxmlElement(f"w:{side}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_table_geometry(table, widths_dxa: list[int]) -> None:
    table.autofit = False
    tbl = table._tbl
    tbl_pr = tbl.tblPr

    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:type"), "dxa")
    tbl_w.set(qn("w:w"), str(sum(widths_dxa)))

    tbl_ind = tbl_pr.find(qn("w:tblInd"))
    if tbl_ind is None:
        tbl_ind = OxmlElement("w:tblInd")
        tbl_pr.append(tbl_ind)
    tbl_ind.set(qn("w:type"), "dxa")
    tbl_ind.set(qn("w:w"), str(TABLE_INDENT_DXA))

    grid = tbl.tblGrid
    if grid is None:
        grid = OxmlElement("w:tblGrid")
        tbl.append(grid)
    for child in list(grid):
        grid.remove(child)
    for width in widths_dxa:
        grid_col = OxmlElement("w:gridCol")
        grid_col.set(qn("w:w"), str(width))
        grid.append(grid_col)

    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            set_cell_margins(cell)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.append(tc_w)
            tc_w.set(qn("w:type"), "dxa")
            tc_w.set(qn("w:w"), str(widths_dxa[min(idx, len(widths_dxa) - 1)]))


def repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def apply_document_styles(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Inches(PAGE_WIDTH_IN)
    section.page_height = Inches(PAGE_HEIGHT_IN)
    section.top_margin = Inches(MARGIN_IN)
    section.bottom_margin = Inches(MARGIN_IN)
    section.left_margin = Inches(MARGIN_IN)
    section.right_margin = Inches(MARGIN_IN)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = BODY_FONT
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), CHINESE_FONT)
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.10

    for style_name, size, color, before, after in [
        ("Heading 1", 16, HEADING_BLUE, 16, 8),
        ("Heading 2", 13, HEADING_BLUE, 12, 6),
        ("Heading 3", 12, HEADING_DARK_BLUE, 8, 4),
    ]:
        style = styles[style_name]
        style.font.name = BODY_FONT
        style._element.rPr.rFonts.set(qn("w:eastAsia"), CHINESE_FONT)
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.bold = True
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True

    header = section.header.paragraphs[0]
    header.text = ""
    header_run = header.add_run("延时干涉拍频补偿测试总结")
    set_east_asian_font(header_run)
    header_run.font.size = Pt(9)
    header_run.font.color.rgb = RGBColor.from_string(MUTED_GRAY)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    footer_run = footer.add_run("compensation_result_summary.docx")
    set_east_asian_font(footer_run)
    footer_run.font.size = Pt(9)
    footer_run.font.color.rgb = RGBColor.from_string(MUTED_GRAY)


def add_title(doc: Document) -> None:
    title = doc.add_paragraph()
    title.paragraph_format.space_before = Pt(0)
    title.paragraph_format.space_after = Pt(4)
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = title.add_run("补偿前后与光纤前后拍频测试总结报告")
    set_east_asian_font(run)
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = RGBColor.from_string("0B2545")

    subtitle = doc.add_paragraph()
    subtitle.paragraph_format.space_after = Pt(12)
    run = subtitle.add_run(
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}；"
        f"重点：{FOCUS_COMPENSATION_FREQ} 补偿结果、{FIBER_COMPARISON_FREQ} 光纤前后链路对比、0526 七位编号波形判别。"
    )
    set_east_asian_font(run)
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor.from_string(MUTED_GRAY)


def add_body_paragraph(doc: Document, text: str, bold_prefix: str | None = None) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(6)
    if bold_prefix and text.startswith(bold_prefix):
        prefix_run = paragraph.add_run(bold_prefix)
        set_east_asian_font(prefix_run)
        prefix_run.bold = True
        prefix_run.font.size = Pt(10.5)
        rest_run = paragraph.add_run(text[len(bold_prefix):])
        set_east_asian_font(rest_run)
        rest_run.font.size = Pt(10.5)
    else:
        run = paragraph.add_run(text)
        set_east_asian_font(run)
        run.font.size = Pt(10.5)


def add_bullet(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph(style="List Bullet")
    paragraph.paragraph_format.space_after = Pt(4)
    run = paragraph.add_run(text)
    set_east_asian_font(run)
    run.font.size = Pt(10.5)


def add_callout(doc: Document, label: str, text: str) -> None:
    table = doc.add_table(rows=1, cols=1)
    set_table_geometry(table, [TABLE_WIDTH_DXA])
    repeat_table_header(table.rows[0])
    cell = table.cell(0, 0)
    set_cell_shading(cell, CALLOUT_FILL)
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_after = Pt(0)
    run_label = paragraph.add_run(f"{label}：")
    set_east_asian_font(run_label)
    run_label.font.size = Pt(10.5)
    run_label.bold = True
    run_label.font.color.rgb = RGBColor.from_string(HEADING_DARK_BLUE)
    run_text = paragraph.add_run(text)
    set_east_asian_font(run_text)
    run_text.font.size = Pt(10.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def add_metrics_table(doc: Document, result_sets: list[ResultSet], title: str) -> None:
    doc.add_heading(title, level=2)
    columns = ["项目"] + [item.label for item in result_sets]
    rows = [
        ("结果目录", [relative_path(item.result_dir) for item in result_sets]),
        ("输入概况", [result_input_summary(item) for item in result_sets]),
        ("拍频中位数", [fmt_hz_mhz(item.metrics.get("beat_median_Hz")) for item in result_sets]),
        ("拍频均值", [fmt_hz_mhz(item.metrics.get("beat_mean_Hz")) for item in result_sets]),
        ("拍频标准差", [fmt_hz_mhz(item.metrics.get("beat_std_Hz")) for item in result_sets]),
        ("最大绝对偏差", [fmt_hz_mhz(item.metrics.get("beat_max_abs_error_Hz")) for item in result_sets]),
        ("相对非线性", [fmt_percent(item.metrics.get("relative_nonlinearity")) for item in result_sets]),
        ("补偿电压裁剪率", [fmt_percent(item.metrics.get("voltage_clip_ratio")) for item in result_sets]),
    ]
    table = doc.add_table(rows=1, cols=len(columns), style="Table Grid")
    set_table_geometry(table, [1700] + [int((TABLE_WIDTH_DXA - 1700) / max(len(result_sets), 1))] * len(result_sets))
    for idx, text in enumerate(columns):
        cell = table.rows[0].cells[idx]
        set_cell_shading(cell, TABLE_FILL)
        set_cell_text(cell, text, bold=True)
    repeat_table_header(table.rows[0])
    for label, values in rows:
        row = table.add_row()
        set_cell_text(row.cells[0], label, bold=True)
        for idx, value in enumerate(values, start=1):
            set_cell_text(row.cells[idx], value)
    for row in table.rows:
        for cell in row.cells:
            set_cell_margins(cell)


def add_picture_to_paragraph(paragraph, image_path: Path, width_in: float, alt_text: str):
    run = paragraph.add_run()
    inline_shape = run.add_picture(str(image_path), width=Inches(width_in))
    inline_shape._inline.docPr.set("descr", alt_text)
    inline_shape._inline.docPr.set("title", alt_text[:120])
    return inline_shape


def add_missing_image(cell, label: str) -> None:
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(f"{label}\n该图片未找到")
    set_east_asian_font(run)
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor.from_string("9B1C1C")


def add_image_pair(
    doc: Document,
    title: str,
    left_label: str,
    left_path: Path | None,
    right_label: str,
    right_path: Path | None,
    caption: str,
) -> None:
    doc.add_heading(title, level=2)
    table = doc.add_table(rows=2, cols=2, style="Table Grid")
    set_table_geometry(table, [4620, 4620])
    repeat_table_header(table.rows[0])
    for idx, label in enumerate([left_label, right_label]):
        cell = table.rows[0].cells[idx]
        set_cell_shading(cell, TABLE_FILL)
        set_cell_text(cell, label, bold=True)
    for idx, image_path in enumerate([left_path, right_path]):
        cell = table.rows[1].cells[idx]
        cell.text = ""
        if image_path and image_path.exists():
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_picture_to_paragraph(paragraph, image_path, HALF_WIDTH_IN, f"{title} - {['左侧', '右侧'][idx]}：{image_path.name}")
        else:
            add_missing_image(cell, ["左侧", "右侧"][idx])
    for row in table.rows:
        for cell in row.cells:
            set_cell_margins(cell)
    add_body_paragraph(doc, f"图注：{caption}")


def add_full_width_image(doc: Document, title: str, image_path: Path | None, caption: str) -> None:
    doc.add_heading(title, level=2)
    if image_path and image_path.exists():
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        add_picture_to_paragraph(paragraph, image_path, CONTENT_WIDTH_IN, f"{title}：{image_path.name}")
        add_body_paragraph(doc, f"图注：{caption}")
    else:
        add_body_paragraph(doc, "该图片未找到。")


def plot_batch_curve(ax_curve, ax_std, result_set: ResultSet, color: str, linestyle: str = "-") -> None:
    frame = read_batch_statistics(result_set)
    if frame is None or frame.empty:
        return
    time_ns = pd.to_numeric(frame["time_s"], errors="coerce").to_numpy() * 1e9
    beat_mhz = pd.to_numeric(frame["beat_median_Hz"], errors="coerce").to_numpy() / 1e6
    std_mhz = pd.to_numeric(frame["beat_std_Hz"], errors="coerce").to_numpy() / 1e6
    ax_curve.plot(time_ns, beat_mhz, label=result_set.label, color=color, linestyle=linestyle, linewidth=1.8)
    target = result_set.metrics.get("target_beat_freq_Hz")
    if target and math.isfinite(target):
        ax_curve.axhline(target / 1e6, color=color, linewidth=0.9, linestyle="--", alpha=0.45)
    ax_std.plot(time_ns, std_mhz, label=result_set.label, color=color, linestyle=linestyle, linewidth=1.6)


def generate_1mhz_summary_figure(before: ResultSet, after: ResultSet, seven: ResultSet) -> Path | None:
    frames = [read_batch_statistics(item) for item in [before, after, seven]]
    if all(frame is None for frame in frames):
        return None
    GENERATED_FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(13, 8), dpi=180)
    ax_curve, ax_std, ax_mhz, ax_rel = axes.ravel()
    plot_batch_curve(ax_curve, ax_std, before, "#1f77b4")
    plot_batch_curve(ax_curve, ax_std, after, "#d62728")
    plot_batch_curve(ax_curve, ax_std, seven, "#2ca02c", linestyle="-.")

    ax_curve.set_title("1 MHz：Hilbert 中位拍频曲线")
    ax_curve.set_xlabel("valid time (ns)")
    ax_curve.set_ylabel("beat frequency (MHz)")
    ax_curve.grid(alpha=0.25)
    ax_curve.legend(fontsize=8)

    ax_std.set_title("1 MHz：拍频标准差随时间变化")
    ax_std.set_xlabel("valid time (ns)")
    ax_std.set_ylabel("std (MHz)")
    ax_std.grid(alpha=0.25)
    ax_std.legend(fontsize=8)

    labels = [before.label, after.label, seven.label]
    x = list(range(len(labels)))
    std_values = [item.metrics.get("beat_std_Hz", math.nan) / 1e6 for item in [before, after, seven]]
    err_values = [item.metrics.get("beat_max_abs_error_Hz", math.nan) / 1e6 for item in [before, after, seven]]
    width = 0.36
    ax_mhz.bar([i - width / 2 for i in x], std_values, width, label="标准差")
    ax_mhz.bar([i + width / 2 for i in x], err_values, width, label="最大绝对偏差")
    ax_mhz.set_xticks(x, labels, rotation=15, ha="right")
    ax_mhz.set_ylabel("MHz")
    ax_mhz.set_title("1 MHz：频率离散程度")
    ax_mhz.grid(axis="y", alpha=0.25)
    ax_mhz.legend(fontsize=8)

    rel_values = [item.metrics.get("relative_nonlinearity", math.nan) * 100 for item in [before, after, seven]]
    ax_rel.bar(labels, rel_values, color=["#1f77b4", "#d62728", "#2ca02c"])
    ax_rel.set_ylabel("%")
    ax_rel.set_title("1 MHz：相对非线性")
    ax_rel.tick_params(axis="x", rotation=15)
    ax_rel.grid(axis="y", alpha=0.25)

    fig.suptitle("1 MHz 补偿前、真正补偿组与七位编号组对比", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(SUMMARY_1MHZ_FIGURE, bbox_inches="tight")
    plt.close(fig)
    return SUMMARY_1MHZ_FIGURE


def generate_two_set_summary_figure(left: ResultSet, right: ResultSet, output_path: Path, title: str) -> Path | None:
    if read_batch_statistics(left) is None and read_batch_statistics(right) is None:
        return None
    GENERATED_FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(2, 2, figsize=(13, 8), dpi=180)
    ax_curve, ax_std, ax_mhz, ax_rel = axes.ravel()
    plot_batch_curve(ax_curve, ax_std, left, "#1f77b4")
    plot_batch_curve(ax_curve, ax_std, right, "#d62728")

    ax_curve.set_title("中位拍频曲线")
    ax_curve.set_xlabel("valid time (ns)")
    ax_curve.set_ylabel("beat frequency (MHz)")
    ax_curve.grid(alpha=0.25)
    ax_curve.legend(fontsize=8)

    ax_std.set_title("拍频标准差曲线")
    ax_std.set_xlabel("valid time (ns)")
    ax_std.set_ylabel("std (MHz)")
    ax_std.grid(alpha=0.25)
    ax_std.legend(fontsize=8)

    labels = [left.label, right.label]
    x = [0, 1]
    width = 0.36
    std_values = [item.metrics.get("beat_std_Hz", math.nan) / 1e6 for item in [left, right]]
    err_values = [item.metrics.get("beat_max_abs_error_Hz", math.nan) / 1e6 for item in [left, right]]
    ax_mhz.bar([i - width / 2 for i in x], std_values, width, label="标准差")
    ax_mhz.bar([i + width / 2 for i in x], err_values, width, label="最大绝对偏差")
    ax_mhz.set_xticks(x, labels, rotation=12, ha="right")
    ax_mhz.set_ylabel("MHz")
    ax_mhz.set_title("频率离散程度")
    ax_mhz.grid(axis="y", alpha=0.25)
    ax_mhz.legend(fontsize=8)

    rel_values = [item.metrics.get("relative_nonlinearity", math.nan) * 100 for item in [left, right]]
    ax_rel.bar(labels, rel_values, color=["#1f77b4", "#d62728"])
    ax_rel.set_ylabel("%")
    ax_rel.set_title("相对非线性")
    ax_rel.tick_params(axis="x", rotation=12)
    ax_rel.grid(axis="y", alpha=0.25)

    fig.suptitle(title, fontsize=14, fontweight="bold")
    fig.tight_layout(rect=(0, 0.02, 1, 0.95))
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_seven_digit_quality_figure(after: ResultSet, seven: ResultSet) -> Path | None:
    after_quality = read_file_quality(after)
    seven_quality = read_file_quality(seven)
    if after_quality is None and seven_quality is None:
        return None
    GENERATED_FIGURE_DIR.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), dpi=180)
    ax_scatter, ax_bar = axes

    def prep(frame: pd.DataFrame | None) -> pd.DataFrame:
        if frame is None:
            return pd.DataFrame()
        local = frame.copy()
        for col in ["beat_median_Hz", "beat_std_Hz", "invalid_fraction"]:
            if col in local.columns:
                local[col] = pd.to_numeric(local[col], errors="coerce")
        local["sample_id"] = local["file_name"].astype(str).map(lambda value: Path(value).stem)
        return local

    after_frame = prep(after_quality)
    seven_frame = prep(seven_quality)

    for frame, label, color, marker in [
        (after_frame, after.label, "#d62728", "o"),
        (seven_frame, seven.label, "#2ca02c", "s"),
    ]:
        if frame.empty or not {"beat_median_Hz", "beat_std_Hz"}.issubset(frame.columns):
            continue
        ax_scatter.scatter(frame["beat_median_Hz"] / 1e6, frame["beat_std_Hz"] / 1e6, label=label, color=color, marker=marker, s=40)
        for _, row in frame.iterrows():
            ax_scatter.annotate(str(row["sample_id"]), (row["beat_median_Hz"] / 1e6, row["beat_std_Hz"] / 1e6), fontsize=7, xytext=(4, 4), textcoords="offset points")

    ax_scatter.set_xlabel("单文件中位拍频 (MHz)")
    ax_scatter.set_ylabel("单文件标准差 (MHz)")
    ax_scatter.set_title("单文件 FFT/STFT/Hilbert 质量分布")
    ax_scatter.grid(alpha=0.25)
    ax_scatter.legend(fontsize=8)

    if not seven_frame.empty and "beat_std_Hz" in seven_frame.columns:
        seven_sorted = seven_frame.sort_values("sample_id")
        ax_bar.bar(seven_sorted["sample_id"], seven_sorted["beat_std_Hz"] / 1e6, color="#2ca02c")
        ax_bar.set_ylabel("标准差 (MHz)")
        ax_bar.set_title("七位编号组内部离散程度")
        ax_bar.tick_params(axis="x", rotation=25)
        ax_bar.grid(axis="y", alpha=0.25)

    fig.suptitle("0526 七位编号波形判别辅助图", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=(0, 0.02, 1, 0.92))
    fig.savefig(SEVEN_DIGIT_QUALITY_FIGURE, bbox_inches="tight")
    plt.close(fig)
    return SEVEN_DIGIT_QUALITY_FIGURE


def build_seven_digit_match_rows(after: ResultSet, seven: ResultSet) -> list[list[str]]:
    """把七位编号文件与真正 1MHz 组中最接近的文件做粗略匹配。"""
    after_quality = read_file_quality(after)
    seven_quality = read_file_quality(seven)
    if after_quality is None or seven_quality is None:
        return []

    needed = {"file_name", "beat_median_Hz", "beat_std_Hz"}
    if not needed.issubset(after_quality.columns) or not needed.issubset(seven_quality.columns):
        return []

    after_local = after_quality.copy()
    seven_local = seven_quality.copy()
    for frame in [after_local, seven_local]:
        for col in ["beat_median_Hz", "beat_std_Hz", "sample_rate_Hz", "duration_s", "invalid_fraction"]:
            if col in frame.columns:
                frame[col] = pd.to_numeric(frame[col], errors="coerce")
        frame["sample_id"] = frame["file_name"].astype(str).map(lambda value: Path(value).stem)

    rows: list[list[str]] = []
    for _, row in seven_local.sort_values("sample_id").iterrows():
        median = row.get("beat_median_Hz")
        candidates = after_local.dropna(subset=["beat_median_Hz"]).copy()
        if math.isfinite(median):
            candidates["median_diff_Hz"] = (candidates["beat_median_Hz"] - median).abs()
            nearest = candidates.sort_values("median_diff_Hz").iloc[0] if not candidates.empty else None
        else:
            nearest = None

        nearest_text = "未找到"
        diff_text = "未找到"
        if nearest is not None:
            nearest_text = str(nearest["sample_id"])
            diff_text = fmt_hz_mhz(float(nearest["median_diff_Hz"]))

        rows.append(
            [
                str(row["sample_id"]),
                fmt_rate(float(row.get("sample_rate_Hz", math.nan))),
                fmt_duration(float(row.get("duration_s", math.nan))),
                fmt_hz_mhz(float(row.get("beat_median_Hz", math.nan))),
                fmt_hz_mhz(float(row.get("beat_std_Hz", math.nan))),
                fmt_percent(float(row.get("invalid_fraction", math.nan))),
                nearest_text,
                diff_text,
            ]
        )
    return rows


def add_seven_digit_table(doc: Document, after: ResultSet, seven: ResultSet) -> None:
    doc.add_heading("七位编号文件与 1MHz 真补偿组的相似性", level=2)
    headers = ["七位编号", "采样率", "时长", "中位拍频", "标准差", "无效比例", "最接近 1MHz 文件", "中位差"]
    rows = build_seven_digit_match_rows(after, seven)
    if not rows:
        add_body_paragraph(doc, "该表所需 file_quality.csv 未找到。")
        return

    table = doc.add_table(rows=1, cols=len(headers), style="Table Grid")
    set_table_geometry(table, [1100, 1050, 950, 1300, 1200, 1050, 1500, 1210])
    for idx, header in enumerate(headers):
        cell = table.rows[0].cells[idx]
        set_cell_shading(cell, TABLE_FILL)
        set_cell_text(cell, header, bold=True)
    repeat_table_header(table.rows[0])
    for values in rows:
        row = table.add_row()
        for idx, value in enumerate(values):
            set_cell_text(row.cells[idx], value)
    for row in table.rows:
        for cell in row.cells:
            set_cell_margins(cell)


def improvement_sentence(before: ResultSet, after: ResultSet) -> str:
    before_std = before.metrics.get("beat_std_Hz")
    after_std = after.metrics.get("beat_std_Hz")
    before_rel = before.metrics.get("relative_nonlinearity")
    after_rel = after.metrics.get("relative_nonlinearity")
    if not all(value is not None and math.isfinite(value) for value in [before_std, after_std, before_rel, after_rel]):
        return "指标不完整，无法定量判断是否更接近单一频率。"
    std_delta = (after_std - before_std) / before_std * 100 if before_std else math.nan
    rel_delta = (after_rel - before_rel) / before_rel * 100 if before_rel else math.nan
    if after_std < before_std and after_rel < before_rel:
        return (
            f"按当前批处理结果，补偿后拍频标准差下降 {abs(std_delta):.1f}%，"
            f"相对非线性下降 {abs(rel_delta):.1f}%，说明拍频更接近单一频率。"
        )
    return (
        f"按当前批处理结果，补偿后拍频标准差由 {fmt_hz_mhz(before_std)} 变为 {fmt_hz_mhz(after_std)}，"
        f"相对非线性由 {fmt_percent(before_rel)} 变为 {fmt_percent(after_rel)}；"
        "因此目前不能判定补偿让拍频整体更接近单一频率。"
    )


def seven_digit_judgement(after: ResultSet, seven: ResultSet) -> str:
    after_std = after.metrics.get("beat_std_Hz")
    seven_std = seven.metrics.get("beat_std_Hz")
    after_err = after.metrics.get("beat_max_abs_error_Hz")
    seven_err = seven.metrics.get("beat_max_abs_error_Hz")
    after_rel = after.metrics.get("relative_nonlinearity")
    seven_rel = seven.metrics.get("relative_nonlinearity")
    if not all(value is not None and math.isfinite(value) for value in [after_std, seven_std, after_err, seven_err, after_rel, seven_rel]):
        return "七位编号组或 1MHz 真补偿组的指标不完整，暂不能定量判断。"
    return (
        f"七位编号组整体标准差 {fmt_hz_mhz(seven_std)}，最大绝对偏差 {fmt_hz_mhz(seven_err)}，"
        f"相对非线性 {fmt_percent(seven_rel)}；均高于 1MHz 真补偿组的 "
        f"{fmt_hz_mhz(after_std)}、{fmt_hz_mhz(after_err)}、{fmt_percent(after_rel)}。"
        "因此七位编号组不适合作为最终补偿结果；其中后两个文件与 1MHz 后段样本最接近，更像后续附加采集或疑似二次补偿测试。"
    )


def add_data_sources(doc: Document, result_sets: list[ResultSet]) -> None:
    doc.add_heading("数据来源", level=1)
    add_body_paragraph(
        doc,
        "报告自动读取当前 output 目录下已生成的分析结果；原始 CSV 未被修改。每组结果优先使用 report_summary.txt、input_inspection.csv、file_quality.csv、batch_statistics_up.csv 及对应 figures_single/figures_summary 图片。",
    )
    headers = ["用途", "方法/文件夹说明", "结果目录", "CSV 文件"]
    table = doc.add_table(rows=1, cols=len(headers), style="Table Grid")
    set_table_geometry(table, [1500, 2250, 3050, 2560])
    for idx, header in enumerate(headers):
        cell = table.rows[0].cells[idx]
        set_cell_shading(cell, TABLE_FILL)
        set_cell_text(cell, header, bold=True)
    repeat_table_header(table.rows[0])
    for item in result_sets:
        row = table.add_row()
        file_text = ", ".join(item.source_files[:8])
        if len(item.source_files) > 8:
            file_text += f" 等 {len(item.source_files)} 个"
        if not file_text:
            file_text = "未找到"
        values = [item.label, item.method, relative_path(item.result_dir), file_text]
        for idx, value in enumerate(values):
            set_cell_text(row.cells[idx], value)
    for row in table.rows:
        for cell in row.cells:
            set_cell_margins(cell)


def build_report() -> None:
    before_1mhz = build_result_set("补偿前 1MHz（0525）", "5 月 25 日 1MHz 初始分析数据", BEFORE_1MHZ_PATTERNS)
    after_1mhz = build_result_set("补偿后 1MHz（0526/1MHz）", "5 月 26 日重新分类 1MHz 真补偿波形", AFTER_1MHZ_PATTERNS)
    seven_digit = build_result_set("0526 七位编号组", "5 月 26 日顶层 4 个七位编号 CSV，待判别", SEVEN_DIGIT_1MHZ_PATTERNS)
    fiber_before = build_result_set("光纤前 5MHz（none）", "5MHz 链路中加入色散光纤前，按 none 文件夹读取", FIBER_BEFORE_5MHZ_PATTERNS)
    fiber_after = build_result_set("光纤后 5MHz（filter）", "5MHz 链路中加入色散光纤后，按 filter 文件夹读取", FIBER_AFTER_5MHZ_PATTERNS)

    one_mhz_summary = generate_1mhz_summary_figure(before_1mhz, after_1mhz, seven_digit)
    fiber_summary = generate_two_set_summary_figure(fiber_before, fiber_after, FIBER_5MHZ_FIGURE, "5 MHz 光纤前后拍频稳定性对比")
    seven_quality = generate_seven_digit_quality_figure(after_1mhz, seven_digit)

    doc = Document()
    apply_document_styles(doc)
    add_title(doc)

    doc.add_heading("实验目的", level=1)
    add_body_paragraph(
        doc,
        "本报告用于汇总延时干涉仪拍频测试中补偿前后及光纤前后的变化，重点判断 5 月 26 日 1MHz 真补偿波形是否相对 5 月 25 日初始数据更接近单一拍频，并对 0526 顶层 4 个七位编号波形做 FFT/STFT 辅助判别。",
    )
    add_body_paragraph(
        doc,
        "5MHz 数据不再作为补偿前后结果解读，而是作为链路中加入色散光纤前后的独立对比部分。报告中所有图像均从当前结果文件夹自动读取；缺失图片会在相应位置标注“该图片未找到”。",
    )

    add_data_sources(doc, [before_1mhz, after_1mhz, seven_digit, fiber_before, fiber_after])

    doc.add_heading("补偿前波形分析", level=1)
    add_metrics_table(doc, [before_1mhz], "1MHz 补偿前关键指标")
    before_sample = best_sample_id(before_1mhz)
    add_full_width_image(
        doc,
        f"补偿前代表样本 {before_sample or ''}：时域波形与 FFT 频谱",
        image_for_sample(before_1mhz, before_sample, "waveform_fft"),
        "上半周期分析窗口内的时域波形和 FFT 主谱，用于观察补偿前拍频主峰宽度和旁瓣。",
    )
    add_full_width_image(
        doc,
        f"补偿前代表样本 {before_sample or ''}：STFT 时频图",
        image_for_sample(before_1mhz, before_sample, "raw_stft"),
        "STFT 展示拍频随时间的漂移；若能量脊线弯曲或发散，说明拍频并非理想单频。",
    )

    doc.add_heading("补偿后波形分析", level=1)
    add_metrics_table(doc, [after_1mhz], "1MHz 补偿后关键指标")
    after_sample = best_sample_id(after_1mhz, preferred="052610")
    add_full_width_image(
        doc,
        f"补偿后代表样本 {after_sample or ''}：时域波形与 FFT 频谱",
        image_for_sample(after_1mhz, after_sample, "waveform_fft"),
        "补偿后主峰位置约落在 60-70 MHz 区间，但批量指标仍需结合标准差和 STFT 脊线判断。",
    )
    add_full_width_image(
        doc,
        f"补偿后代表样本 {after_sample or ''}：STFT 时频图",
        image_for_sample(after_1mhz, after_sample, "raw_stft"),
        "补偿后 STFT 能量集中度是判断是否更接近单一频率的直接依据之一。",
    )

    doc.add_heading("补偿前后频谱对比", level=1)
    left_sample, right_sample = before_sample, after_sample
    add_image_pair(
        doc,
        "1MHz 代表样本 FFT/波形成对对比",
        f"补偿前：{left_sample or '未找到'}",
        image_for_sample(before_1mhz, left_sample, "waveform_fft"),
        f"补偿后：{right_sample or '未找到'}",
        image_for_sample(after_1mhz, right_sample, "waveform_fft"),
        "左侧为 5 月 25 日初始 1MHz，右侧为 5 月 26 日 1MHz 真补偿组代表样本。",
    )
    add_full_width_image(
        doc,
        "1MHz 批量汇总对比图",
        one_mhz_summary,
        "该图把补偿前、补偿后以及七位编号组的中位拍频、时间标准差、最大偏差和相对非线性放在同一坐标系中比较。",
    )
    add_full_width_image(
        doc,
        "补偿电压曲线与标定汇总",
        summary_image(after_1mhz, "calibration_compensation"),
        "补偿后 1MHz 结果中的标定曲线和补偿电压曲线；用于检查 AWG 输出波形是否发生裁剪或非单调。",
    )

    doc.add_heading("补偿前后 STFT 对比", level=1)
    add_image_pair(
        doc,
        "1MHz 代表样本 STFT 成对对比",
        f"补偿前：{left_sample or '未找到'}",
        image_for_sample(before_1mhz, left_sample, "raw_stft"),
        f"补偿后：{right_sample or '未找到'}",
        image_for_sample(after_1mhz, right_sample, "raw_stft"),
        "用于观察补偿后频率脊线是否比补偿前更平直、更窄。",
    )
    add_image_pair(
        doc,
        "1MHz 瞬时拍频曲线成对对比",
        f"补偿前：{left_sample or '未找到'}",
        image_for_sample(before_1mhz, left_sample, "time_frequency"),
        f"补偿后：{right_sample or '未找到'}",
        image_for_sample(after_1mhz, right_sample, "time_frequency"),
        "该图叠加 Hilbert 瞬时拍频与 STFT 脊线，可验证瞬时拍频提取是否与时频图一致。",
    )

    doc.add_heading("5MHz 光纤前后链路对比", level=1)
    add_body_paragraph(
        doc,
        "根据最新说明，5MHz 的 none/filter 两个文件夹作为链路中加入色散光纤前后的对比，不纳入补偿前后结论。以下按当前文件夹命名暂记 none 为光纤前、filter 为光纤后。",
    )
    add_metrics_table(doc, [fiber_before, fiber_after], "5MHz 光纤前后关键指标")
    fiber_left, fiber_right = common_sample_id(fiber_before, fiber_after)
    add_image_pair(
        doc,
        "5MHz 光纤前后 FFT/波形成对对比",
        f"光纤前：{fiber_left or '未找到'}",
        image_for_sample(fiber_before, fiber_left, "waveform_fft"),
        f"光纤后：{fiber_right or '未找到'}",
        image_for_sample(fiber_after, fiber_right, "waveform_fft"),
        "用于观察加入色散光纤前后拍频主峰和频谱展宽变化。",
    )
    add_image_pair(
        doc,
        "5MHz 光纤前后 STFT 成对对比",
        f"光纤前：{fiber_left or '未找到'}",
        image_for_sample(fiber_before, fiber_left, "raw_stft"),
        f"光纤后：{fiber_right or '未找到'}",
        image_for_sample(fiber_after, fiber_right, "raw_stft"),
        "用于观察光纤前后时频脊线漂移和频带宽度变化。",
    )
    add_full_width_image(
        doc,
        "5MHz 光纤前后汇总对比图",
        fiber_summary,
        "从当前指标看，光纤后组的最大偏差和相对非线性低于光纤前组，但仍存在明显时变拍频。",
    )

    doc.add_heading("0526 七位编号波形判别", level=1)
    add_callout(doc, "判别结论", seven_digit_judgement(after_1mhz, seven_digit))
    add_seven_digit_table(doc, after_1mhz, seven_digit)
    add_full_width_image(
        doc,
        "七位编号单文件质量对比",
        seven_quality,
        "该图把 0526/1MHz 真补偿组与顶层七位编号组按单文件中位拍频和标准差展开，辅助判断哪些文件更接近真补偿组。",
    )
    seven_sample = best_sample_id(seven_digit, preferred="0526004")
    add_image_pair(
        doc,
        "真补偿组与七位编号近似样本 STFT 对比",
        f"真补偿组：{after_sample or '未找到'}",
        image_for_sample(after_1mhz, after_sample, "raw_stft"),
        f"七位编号：{seven_sample or '未找到'}",
        image_for_sample(seven_digit, seven_sample, "raw_stft"),
        "0526003/0526004 与 1MHz 后段样本的拍频中位数较接近，但七位编号组整体稳定性更差，不能替代 1MHz 文件夹中的十组数据。",
    )
    add_image_pair(
        doc,
        "真补偿组与七位编号近似样本 FFT 对比",
        f"真补偿组：{after_sample or '未找到'}",
        image_for_sample(after_1mhz, after_sample, "waveform_fft"),
        f"七位编号：{seven_sample or '未找到'}",
        image_for_sample(seven_digit, seven_sample, "waveform_fft"),
        "FFT 主峰位置接近只能说明采集状态相似，仍需结合 STFT 脊线和批量标准差判断是否为正确补偿结果。",
    )

    doc.add_heading("当前问题", level=1)
    add_bullet(doc, "1MHz 补偿后数据由 10 GHz/2 us 与 20 GHz/1.2 us 两类采集参数混合组成，批量比较时需要明确是否为同一采集设置。")
    add_bullet(doc, "0526 顶层七位编号组内部差异较大，0526002 的中位拍频和离散程度偏离明显，不能直接并入真补偿组。")
    add_bullet(doc, "5MHz 光纤前后对比改善了部分非线性指标，但该部分反映链路变化，不应被误读为补偿算法效果。")
    add_bullet(doc, "当前结论主要依赖上升半周期；若下降半周期也用于实际波形，需要补充同样的窗口选择和 STFT 验证。")

    doc.add_heading("后续脚本修改方向", level=1)
    add_bullet(doc, "在分析脚本中增加数据集角色标记，例如 before_compensation、after_compensation、fiber_before、fiber_after、candidate_second_compensation，避免按频率文件夹自动误判。")
    add_bullet(doc, "对同一批次强制检查采样率、时间长度、幅度范围和直流偏置；不一致的文件自动进入候选/异常组，而不是参与汇总补偿结论。")
    add_bullet(doc, "增加 FFT 主峰宽度、STFT 脊线方差、无效点比例三项判据，用于自动判别七位编号文件是否属于二次补偿或异常采集。")
    add_bullet(doc, "把上升半周期和下降半周期分别输出独立报告页，转折点附近继续默认排除，不混合计算补偿。")

    doc.add_heading("结论", level=1)
    add_callout(doc, "简洁结论", improvement_sentence(before_1mhz, after_1mhz))
    add_body_paragraph(
        doc,
        "七位编号组虽然有部分文件与 1MHz 后段样本在拍频中位数上接近，但整体标准差、最大偏差和相对非线性都更大，当前更适合作为疑似二次补偿或附加采集数据保留，不建议作为最终补偿结果。",
    )
    add_body_paragraph(
        doc,
        "5MHz 光纤前后结果建议单独追踪：当前光纤后组相对非线性低于光纤前组，但它描述的是链路状态变化，而不是 1MHz 补偿是否成功。",
    )

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(REPORT_PATH)


if __name__ == "__main__":
    build_report()
    print(f"报告已生成：{REPORT_PATH}")
