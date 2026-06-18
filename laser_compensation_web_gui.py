# -*- coding: utf-8 -*-
"""本地网页界面：批量运行延时干涉拍频分析并查看结果。"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


PROJECT_DIR = Path(__file__).resolve().parent
ANALYSIS_SCRIPT = PROJECT_DIR / "analyze_laser_compensation.py"
DEFAULT_INPUT_DIR = PROJECT_DIR / "data_raw"
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "output"


class RunState:
    """保存当前运行状态，供网页轮询。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.process: subprocess.Popen[str] | None = None
        self.running = False
        self.return_code: int | None = None
        self.log_lines: list[str] = []
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.output_dir = DEFAULT_OUTPUT_DIR
        self.last_command: list[str] = []

    def append_log(self, text: str) -> None:
        with self.lock:
            self.log_lines.append(text)
            if len(self.log_lines) > 3000:
                self.log_lines = self.log_lines[-3000:]

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "running": self.running,
                "return_code": self.return_code,
                "log": "".join(self.log_lines),
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "output_dir": str(self.output_dir),
                "last_command": self.last_command,
            }


STATE = RunState()


INDEX_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>延时干涉拍频批量分析</title>
  <style>
    :root {
      color-scheme: light;
      --border: #d8e0ea;
      --text: #172033;
      --muted: #667085;
      --surface: #ffffff;
      --band: #f6f8fb;
      --accent: #1769c2;
      --accent-strong: #0f4f94;
      --soft-accent: #eaf3ff;
      --danger: #b42318;
      --shadow: 0 12px 32px rgba(16, 24, 40, .08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif;
      color: var(--text);
      background: linear-gradient(135deg, #eef4fb 0%, #f8fafc 45%, #eef2f6 100%);
    }
    header {
      background: linear-gradient(90deg, #122033 0%, #1f3d63 55%, #1769c2 100%);
      color: #fff;
      padding: 16px 24px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }
    header h1 {
      font-size: 18px;
      font-weight: 650;
      margin: 0;
    }
    #statusBadge {
      padding: 5px 11px;
      border: 1px solid rgba(255,255,255,.4);
      border-radius: 999px;
      font-size: 13px;
      background: rgba(255,255,255,.12);
    }
    main {
      display: grid;
      grid-template-columns: 430px minmax(0, 1fr);
      gap: 16px;
      padding: 16px;
      min-height: calc(100vh - 58px);
    }
    section {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      box-shadow: var(--shadow);
    }
    .panel {
      padding: 16px;
      overflow: auto;
      max-height: calc(100vh - 90px);
    }
    .panel h2 {
      font-size: 16px;
      margin: 0 0 12px;
      font-weight: 650;
    }
    .group-title {
      margin: 16px 0 10px;
      padding: 7px 9px;
      border-left: 4px solid var(--accent);
      background: var(--soft-accent);
      border-radius: 4px;
      color: #1f3d63;
      font-size: 13px;
      font-weight: 650;
    }
    .field {
      display: grid;
      grid-template-columns: 132px minmax(0, 1fr);
      gap: 8px;
      align-items: center;
      margin-bottom: 9px;
    }
    label {
      color: var(--muted);
      font-size: 13px;
    }
    input, select {
      width: 100%;
      height: 32px;
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 5px 8px;
      font: inherit;
      background: #fff;
    }
    input:focus, select:focus {
      outline: 2px solid rgba(23,105,194,.22);
      border-color: var(--accent);
    }
    button {
      height: 33px;
      border: 1px solid var(--border);
      border-radius: 6px;
      background: #fff;
      color: var(--text);
      padding: 0 12px;
      font: inherit;
      cursor: pointer;
    }
    button.primary {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
      font-weight: 650;
    }
    button.primary:hover { background: var(--accent-strong); }
    button.danger {
      color: var(--danger);
      border-color: #f0b8b2;
    }
    button:disabled {
      opacity: .55;
      cursor: not-allowed;
    }
    .actions {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
      margin-top: 12px;
    }
    .note {
      color: var(--muted);
      font-size: 12px;
      line-height: 1.45;
      margin-top: 10px;
      word-break: break-all;
    }
    .right {
      display: grid;
      grid-template-rows: 290px minmax(0, 1fr);
      gap: 16px;
      min-width: 0;
    }
    .section-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 1px solid var(--border);
      padding: 10px 12px;
      background: var(--band);
      border-radius: 10px 10px 0 0;
    }
    .section-head h2 { margin: 0; font-size: 15px; }
    pre {
      margin: 0;
      height: calc(100% - 43px);
      overflow: auto;
      padding: 12px;
      background: #0d1117;
      color: #d9e2ef;
      border-radius: 0 0 10px 10px;
      font-family: Consolas, "Courier New", monospace;
      font-size: 12px;
      white-space: pre-wrap;
    }
    .toolbar {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      padding: 10px 12px;
      border-bottom: 1px solid var(--border);
    }
    .results {
      display: grid;
      grid-template-columns: 300px minmax(0, 1fr);
      min-height: 0;
      height: calc(100% - 91px);
    }
    #figureList {
      border-right: 1px solid var(--border);
      overflow: auto;
      padding: 8px;
    }
    .figure-item {
      display: block;
      width: 100%;
      text-align: left;
      height: auto;
      min-height: 31px;
      margin-bottom: 5px;
      overflow-wrap: anywhere;
    }
    .preview {
      overflow: auto;
      padding: 10px;
      background: #fbfcfe;
      border-radius: 0 0 10px 0;
    }
    .preview img {
      max-width: 100%;
      height: auto;
      border: 1px solid var(--border);
      background: #fff;
    }
    @media (max-width: 1040px) {
      main { grid-template-columns: 1fr; }
      .panel { max-height: none; }
      .right { grid-template-rows: 260px 560px; }
    }
  </style>
</head>
<body>
  <header>
    <h1>延时干涉拍频批量分析与补偿</h1>
    <div id="statusBadge">就绪</div>
  </header>
  <main>
    <section class="panel">
      <h2>批量处理参数</h2>

      <div class="group-title">数据路径</div>
      <div class="field"><label>输入目录</label><input id="inputDir"></div>
      <div class="field"><label>输出目录</label><input id="outputDir"></div>

      <div class="group-title">调制与捕获窗口</div>
      <div class="field">
        <label>分析模式</label>
        <select id="mode"><option value="up">up</option><option value="down">down</option><option value="full">full</option></select>
      </div>
      <div class="field"><label>调制频率 Hz</label><input id="modFreq" value="5e6"></div>
      <div class="field">
        <label>窗口模式</label>
        <select id="windowMode"><option value="auto" selected>自动检测</option><option value="theoretical">理论窗口</option><option value="manual">手动窗口</option></select>
      </div>
      <div class="field"><label>周期索引</label><input id="cycleIndex" value="0"></div>
      <div class="field"><label>保护时间 s</label><input id="guardTime" value="10e-9"></div>
      <div class="field"><label>手动起点 s</label><input id="manualWindowStart" placeholder="仅手动窗口使用"></div>
      <div class="field"><label>手动终点 s</label><input id="manualWindowEnd" placeholder="仅手动窗口使用"></div>

      <div class="group-title">滤波与 STFT</div>
      <div class="field"><label>带通下限 Hz</label><input id="bandpassLow" value="30e6"></div>
      <div class="field"><label>带通上限 Hz</label><input id="bandpassHigh" value="1.2e9"></div>
      <div class="field"><label>STFT 窗长</label><input id="stftNperseg" value="1024"></div>
      <div class="field"><label>STFT 重叠</label><input id="stftNoverlap" value="896"></div>
      <div class="field"><label>STFT NFFT</label><input id="stftNfft" value="16384"></div>
      <div class="field"><label>动态范围 dB</label><input id="stftDynamicRangeDb" value="32"></div>
      <div class="field"><label>脊线平滑点</label><input id="stftRidgeSmoothBins" value="9"></div>

      <div class="group-title">补偿输出</div>
      <div class="field"><label>目标拍频 Hz</label><input id="targetBeat" placeholder="留空自动取中位数"></div>
      <div class="field"><label>归一化高电平 V</label><input id="highLevel" value="1.90"></div>
      <div class="field"><label>归一化低电平 V</label><input id="lowLevel" value="0.730"></div>
      <div class="field"><label>目标带宽 nm</label><input id="targetBandwidthNm" value="0.4"></div>
      <div class="field"><label>实测带宽 nm</label><input id="measuredBandwidthNm" placeholder="实验后填写"></div>
      <div class="field"><label>补偿次数</label><input id="compensationIteration" placeholder="留空按文件夹名推断"></div>
      <div class="field"><label>AWG high V</label><input id="awgHighLevel" placeholder="信号源实际高电平"></div>
      <div class="field"><label>AWG low V</label><input id="awgLowLevel" placeholder="信号源实际低电平"></div>
      <div class="field"><label>AWG Vpp V</label><input id="awgVpp" placeholder="可选"></div>
      <div class="field"><label>AWG offset V</label><input id="awgOffset" placeholder="可选"></div>
      <div class="field"><label>AWG 点数</label><input id="numAwgPoints" value="16384"></div>
      <div class="field"><label>试运行文件数</label><input id="maxFiles" placeholder="留空处理全部"></div>
      <div class="field">
        <label>图像输出</label>
        <select id="skipFigures"><option value="false">生成图像</option><option value="true">跳过图像</option></select>
      </div>

      <div class="actions">
        <button id="runButton" class="primary" onclick="startRun()">开始批量处理</button>
        <button id="stopButton" class="danger" onclick="stopRun()" disabled>停止</button>
      </div>
      <div class="actions">
        <button onclick="refreshResults()">刷新结果</button>
        <button onclick="openTarget('output')">打开输出目录</button>
      </div>
      <div class="actions">
        <button onclick="openTarget('figures_single')">单文件图像</button>
        <button onclick="openTarget('figures_summary')">汇总图像</button>
      </div>
      <div class="actions">
        <button onclick="openTarget('compensation')">补偿波形</button>
        <button onclick="openTarget('report')">汇总报告</button>
      </div>
      <div class="note" id="commandPreview"></div>
    </section>

    <div class="right">
      <section>
        <div class="section-head">
          <h2>运行日志</h2>
          <button onclick="clearLog()">清空显示</button>
        </div>
        <pre id="logBox"></pre>
      </section>

      <section>
        <div class="section-head">
          <h2>结果图像预览</h2>
          <span class="note" id="resultCount"></span>
        </div>
        <div class="toolbar">
          <button onclick="showCategory('all')">全部</button>
          <button onclick="showCategory('raw')">原始 STFT</button>
          <button onclick="showCategory('tf')">时频对照</button>
          <button onclick="showCategory('summary')">汇总图</button>
        </div>
        <div class="results">
          <div id="figureList"></div>
          <div class="preview" id="previewPane">处理完成后，左侧会列出 PNG 结果图。</div>
        </div>
      </section>
    </div>
  </main>
<script>
const defaults = DEFAULTS_JSON;
let allFigures = [];
let activeCategory = "all";

function byId(id) { return document.getElementById(id); }

function init() {
  byId("inputDir").value = defaults.input_dir;
  byId("outputDir").value = defaults.output_dir;
  updateCommandPreview();
  for (const id of ["inputDir","outputDir","mode","modFreq","windowMode","cycleIndex","guardTime","manualWindowStart","manualWindowEnd","bandpassLow","bandpassHigh","stftNperseg","stftNoverlap","stftNfft","stftDynamicRangeDb","stftRidgeSmoothBins","targetBeat","highLevel","lowLevel","targetBandwidthNm","measuredBandwidthNm","compensationIteration","awgHighLevel","awgLowLevel","awgVpp","awgOffset","numAwgPoints","maxFiles","skipFigures"]) {
    byId(id).addEventListener("input", updateCommandPreview);
    byId(id).addEventListener("change", updateCommandPreview);
  }
  pollStatus();
  refreshResults();
}

function collectConfig() {
  return {
    input_dir: byId("inputDir").value,
    output_dir: byId("outputDir").value,
    mode: byId("mode").value,
    mod_freq: byId("modFreq").value,
    window_mode: byId("windowMode").value,
    cycle_index: byId("cycleIndex").value,
    guard_time_s: byId("guardTime").value,
    manual_window_start_s: byId("manualWindowStart").value.trim(),
    manual_window_end_s: byId("manualWindowEnd").value.trim(),
    bandpass_low: byId("bandpassLow").value,
    bandpass_high: byId("bandpassHigh").value,
    stft_nperseg: byId("stftNperseg").value,
    stft_noverlap: byId("stftNoverlap").value,
    stft_nfft: byId("stftNfft").value,
    stft_dynamic_range_db: byId("stftDynamicRangeDb").value,
    stft_ridge_smooth_bins: byId("stftRidgeSmoothBins").value,
    target_beat_freq: byId("targetBeat").value.trim(),
    high_level: byId("highLevel").value,
    low_level: byId("lowLevel").value,
    target_bandwidth_nm: byId("targetBandwidthNm").value,
    measured_bandwidth_nm: byId("measuredBandwidthNm").value.trim(),
    compensation_iteration: byId("compensationIteration").value.trim(),
    awg_high_level: byId("awgHighLevel").value.trim(),
    awg_low_level: byId("awgLowLevel").value.trim(),
    awg_vpp: byId("awgVpp").value.trim(),
    awg_offset: byId("awgOffset").value.trim(),
    num_awg_points: byId("numAwgPoints").value,
    max_files: byId("maxFiles").value.trim(),
    skip_figures: byId("skipFigures").value === "true",
  };
}

function commandParts(cfg) {
  let parts = ["python", "analyze_laser_compensation.py", "--input", cfg.input_dir, "--output", cfg.output_dir, "--mode", cfg.mode];
  parts.push("--mod-freq", cfg.mod_freq, "--window-mode", cfg.window_mode);
  parts.push("--cycle-index", cfg.cycle_index, "--guard-time-s", cfg.guard_time_s);
  if (cfg.manual_window_start_s) parts.push("--manual-window-start-s", cfg.manual_window_start_s);
  if (cfg.manual_window_end_s) parts.push("--manual-window-end-s", cfg.manual_window_end_s);
  parts.push("--bandpass-low", cfg.bandpass_low, "--bandpass-high", cfg.bandpass_high);
  parts.push("--stft-nperseg", cfg.stft_nperseg, "--stft-noverlap", cfg.stft_noverlap, "--stft-nfft", cfg.stft_nfft);
  parts.push("--stft-dynamic-range-db", cfg.stft_dynamic_range_db, "--stft-ridge-smooth-bins", cfg.stft_ridge_smooth_bins);
  parts.push("--high-level", cfg.high_level, "--low-level", cfg.low_level, "--target-bandwidth-nm", cfg.target_bandwidth_nm);
  if (cfg.measured_bandwidth_nm) parts.push("--measured-bandwidth-nm", cfg.measured_bandwidth_nm);
  if (cfg.compensation_iteration) parts.push("--compensation-iteration", cfg.compensation_iteration);
  if (cfg.awg_high_level) parts.push("--awg-high-level", cfg.awg_high_level);
  if (cfg.awg_low_level) parts.push("--awg-low-level", cfg.awg_low_level);
  if (cfg.awg_vpp) parts.push("--awg-vpp", cfg.awg_vpp);
  if (cfg.awg_offset) parts.push("--awg-offset", cfg.awg_offset);
  parts.push("--num-awg-points", cfg.num_awg_points);
  if (cfg.target_beat_freq) parts.push("--target-beat-freq", cfg.target_beat_freq);
  if (cfg.max_files) parts.push("--max-files", cfg.max_files);
  if (cfg.skip_figures) parts.push("--skip-figures");
  return parts;
}

function updateCommandPreview() {
  const parts = commandParts(collectConfig());
  byId("commandPreview").textContent = parts.map(p => String(p).includes(" ") ? `"${p}"` : p).join(" ");
}

async function postJson(url, data) {
  const response = await fetch(url, { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data || {}) });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "请求失败");
  return payload;
}

async function startRun() {
  try {
    const payload = await postJson("/api/run", collectConfig());
    byId("logBox").textContent = payload.message + "\n";
    pollStatus();
  } catch (err) {
    alert(err.message);
  }
}

async function stopRun() {
  try {
    await postJson("/api/stop", {});
  } catch (err) {
    alert(err.message);
  }
}

function clearLog() {
  byId("logBox").textContent = "";
}

async function pollStatus() {
  try {
    const response = await fetch("/api/status");
    const data = await response.json();
    byId("statusBadge").textContent = data.running ? "运行中" : (data.return_code === 0 ? "完成" : "就绪");
    byId("runButton").disabled = data.running;
    byId("stopButton").disabled = !data.running;
    if (data.log) {
      byId("logBox").textContent = data.log;
      byId("logBox").scrollTop = byId("logBox").scrollHeight;
    }
    if (!data.running) refreshResults();
  } catch (err) {
    byId("statusBadge").textContent = "连接中断";
  } finally {
    setTimeout(pollStatus, 1000);
  }
}

async function refreshResults() {
  const params = new URLSearchParams({ output_dir: byId("outputDir").value });
  const response = await fetch("/api/results?" + params.toString());
  const data = await response.json();
  allFigures = data.figures || [];
  renderFigureList();
}

function showCategory(category) {
  activeCategory = category;
  renderFigureList();
}

function figureMatches(item) {
    if (activeCategory === "all") return true;
    if (activeCategory === "raw") return item.name.includes("raw_waveform_stft");
    if (activeCategory === "tf") return item.name.includes("time_frequency_reference");
    if (activeCategory === "summary") return item.relative_path.includes("figures_summary");
    return true;
}

function renderFigureList() {
  const list = byId("figureList");
  list.innerHTML = "";
  const visible = allFigures.filter(figureMatches);
  byId("resultCount").textContent = `${visible.length} / ${allFigures.length} 张`;
  if (visible.length === 0) {
    list.textContent = "暂无匹配图像";
    return;
  }
  for (const item of visible) {
    const button = document.createElement("button");
    button.className = "figure-item";
    button.textContent = item.relative_path;
    button.onclick = () => previewFigure(item);
    list.appendChild(button);
  }
}

function previewFigure(item) {
  const pane = byId("previewPane");
  const img = document.createElement("img");
  img.src = "/file?path=" + encodeURIComponent(item.relative_path) + "&output_dir=" + encodeURIComponent(byId("outputDir").value) + "&t=" + Date.now();
  img.alt = item.name;
  pane.innerHTML = "";
  pane.appendChild(img);
}

async function openTarget(target) {
  try {
    await postJson("/api/open", { target, output_dir: byId("outputDir").value });
  } catch (err) {
    alert(err.message);
  }
}

window.addEventListener("load", init);
</script>
</body>
</html>
"""


def find_free_port(preferred_port: int) -> int:
    for port in range(preferred_port, preferred_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("无法找到可用的本地端口")


def parse_json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    return json.loads(raw.decode("utf-8"))


def send_json(handler: BaseHTTPRequestHandler, payload: dict[str, Any], status: int = 200) -> None:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def send_text(handler: BaseHTTPRequestHandler, text: str, content_type: str = "text/html; charset=utf-8") -> None:
    data = text.encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def build_analysis_command(config: dict[str, Any]) -> list[str]:
    command = [
        sys.executable,
        str(ANALYSIS_SCRIPT),
        "--input",
        config["input_dir"],
        "--output",
        config["output_dir"],
        "--mode",
        config["mode"],
        "--mod-freq",
        config["mod_freq"],
        "--window-mode",
        config["window_mode"],
        "--cycle-index",
        config["cycle_index"],
        "--guard-time-s",
        config["guard_time_s"],
        "--bandpass-low",
        config["bandpass_low"],
        "--bandpass-high",
        config["bandpass_high"],
        "--stft-nperseg",
        config["stft_nperseg"],
        "--stft-noverlap",
        config["stft_noverlap"],
        "--stft-nfft",
        config["stft_nfft"],
        "--stft-dynamic-range-db",
        config["stft_dynamic_range_db"],
        "--stft-ridge-smooth-bins",
        config["stft_ridge_smooth_bins"],
        "--high-level",
        config["high_level"],
        "--low-level",
        config["low_level"],
        "--target-bandwidth-nm",
        config["target_bandwidth_nm"],
        "--num-awg-points",
        config["num_awg_points"],
    ]
    if config.get("manual_window_start_s"):
        command.extend(["--manual-window-start-s", config["manual_window_start_s"]])
    if config.get("manual_window_end_s"):
        command.extend(["--manual-window-end-s", config["manual_window_end_s"]])
    if config.get("target_beat_freq"):
        command.extend(["--target-beat-freq", config["target_beat_freq"]])
    if config.get("measured_bandwidth_nm"):
        command.extend(["--measured-bandwidth-nm", config["measured_bandwidth_nm"]])
    if config.get("compensation_iteration"):
        command.extend(["--compensation-iteration", config["compensation_iteration"]])
    if config.get("awg_high_level"):
        command.extend(["--awg-high-level", config["awg_high_level"]])
    if config.get("awg_low_level"):
        command.extend(["--awg-low-level", config["awg_low_level"]])
    if config.get("awg_vpp"):
        command.extend(["--awg-vpp", config["awg_vpp"]])
    if config.get("awg_offset"):
        command.extend(["--awg-offset", config["awg_offset"]])
    if config.get("max_files"):
        command.extend(["--max-files", config["max_files"]])
    if config.get("skip_figures"):
        command.append("--skip-figures")
    return command


def validate_run_config(config: dict[str, Any]) -> tuple[bool, str]:
    input_dir = Path(config.get("input_dir", ""))
    if not ANALYSIS_SCRIPT.exists():
        return False, f"未找到分析脚本：{ANALYSIS_SCRIPT}"
    if not input_dir.exists():
        return False, f"输入目录不存在：{input_dir}"
    has_direct_csv = bool(list(input_dir.glob("*.csv")))
    has_subdir_csv = any(path.is_dir() and bool(list(path.glob("*.csv"))) for path in input_dir.iterdir())
    if not has_direct_csv and not has_subdir_csv:
        return False, f"输入目录或一级子目录中没有 CSV 文件：{input_dir}"
    try:
        float(config.get("mod_freq", "5e6"))
        int(config.get("cycle_index", "0"))
        float(config.get("guard_time_s", "10e-9"))
        float(config.get("bandpass_low", "30e6"))
        float(config.get("bandpass_high", "1.2e9"))
        int(config.get("stft_nperseg", "1024"))
        int(config.get("stft_noverlap", "896"))
        int(config.get("stft_nfft", "16384"))
        float(config.get("stft_dynamic_range_db", "32"))
        int(config.get("stft_ridge_smooth_bins", "9"))
        float(config.get("high_level", "1.90"))
        float(config.get("low_level", "0.730"))
        float(config.get("target_bandwidth_nm", "0.4"))
        int(config.get("num_awg_points", "16384"))
        if config.get("manual_window_start_s"):
            float(config["manual_window_start_s"])
        if config.get("manual_window_end_s"):
            float(config["manual_window_end_s"])
        if config.get("target_beat_freq"):
            float(config["target_beat_freq"])
        if config.get("measured_bandwidth_nm"):
            float(config["measured_bandwidth_nm"])
        if config.get("compensation_iteration"):
            int(float(config["compensation_iteration"]))
        if config.get("awg_high_level"):
            float(config["awg_high_level"])
        if config.get("awg_low_level"):
            float(config["awg_low_level"])
        if config.get("awg_vpp"):
            float(config["awg_vpp"])
        if config.get("awg_offset"):
            float(config["awg_offset"])
        if config.get("max_files"):
            int(float(config["max_files"]))
    except ValueError as exc:
        return False, f"参数格式错误：{exc}"
    if config.get("window_mode") == "manual" and (
        not config.get("manual_window_start_s") or not config.get("manual_window_end_s")
    ):
        return False, "手动窗口模式需要填写手动起点和手动终点"
    return True, ""


def run_analysis_in_thread(command: list[str], output_dir: Path) -> None:
    with STATE.lock:
        STATE.running = True
        STATE.return_code = None
        STATE.started_at = time.time()
        STATE.finished_at = None
        STATE.output_dir = output_dir
        STATE.last_command = command
        STATE.log_lines = ["开始运行：\n", " ".join(command), "\n\n"]

    environment = os.environ.copy()
    environment["PYTHONUTF8"] = "1"
    environment.setdefault("MPLCONFIGDIR", str(PROJECT_DIR / ".matplotlib-cache"))

    try:
        process = subprocess.Popen(
            command,
            cwd=str(PROJECT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
        )
        with STATE.lock:
            STATE.process = process
        assert process.stdout is not None
        for line in process.stdout:
            STATE.append_log(line)
        return_code = process.wait()
        STATE.append_log(f"\n进程结束，返回码：{return_code}\n")
    except Exception as exc:
        return_code = -1
        STATE.append_log(f"\n运行失败：{exc}\n")
    finally:
        with STATE.lock:
            STATE.running = False
            STATE.return_code = return_code
            STATE.finished_at = time.time()
            STATE.process = None


def safe_output_file(output_dir: Path, relative_path: str) -> Path:
    base = output_dir.resolve()
    target = (base / relative_path).resolve()
    if target != base and base not in target.parents:
        raise ValueError("非法文件路径")
    return target


def list_result_figures(output_dir: Path) -> list[dict[str, Any]]:
    figures: list[Path] = []
    if output_dir.exists():
        for folder in output_dir.rglob("figures_single"):
            if folder.is_dir():
                figures.extend(folder.glob("*.png"))
        for folder in output_dir.rglob("figures_summary"):
            if folder.is_dir():
                figures.extend(folder.glob("*.png"))
    figures.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return [
        {
            "name": path.name,
            "relative_path": path.relative_to(output_dir).as_posix(),
            "mtime": path.stat().st_mtime,
            "size": path.stat().st_size,
        }
        for path in figures
    ]


class GuiRequestHandler(BaseHTTPRequestHandler):
    server_version = "LaserCompensationGui/2.0"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/":
            defaults = {"input_dir": str(DEFAULT_INPUT_DIR), "output_dir": str(DEFAULT_OUTPUT_DIR)}
            page = INDEX_HTML.replace("DEFAULTS_JSON", json.dumps(defaults, ensure_ascii=False))
            send_text(self, page)
            return
        if parsed.path == "/api/status":
            send_json(self, STATE.snapshot())
            return
        if parsed.path == "/api/results":
            query = urllib.parse.parse_qs(parsed.query)
            output_dir = Path(query.get("output_dir", [str(STATE.output_dir)])[0])
            send_json(self, {"figures": list_result_figures(output_dir), "output_dir": str(output_dir)})
            return
        if parsed.path == "/file":
            self._send_output_file(parsed)
            return
        send_json(self, {"error": "未找到页面"}, status=404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        try:
            payload = parse_json_body(self)
            if parsed.path == "/api/run":
                self._handle_run(payload)
                return
            if parsed.path == "/api/stop":
                self._handle_stop()
                return
            if parsed.path == "/api/open":
                self._handle_open(payload)
                return
        except Exception as exc:
            send_json(self, {"error": str(exc)}, status=500)
            return
        send_json(self, {"error": "未找到接口"}, status=404)

    def _handle_run(self, config: dict[str, Any]) -> None:
        with STATE.lock:
            if STATE.running:
                send_json(self, {"error": "已有任务正在运行"}, status=409)
                return
        ok, error_message = validate_run_config(config)
        if not ok:
            send_json(self, {"error": error_message}, status=400)
            return
        output_dir = Path(config["output_dir"])
        command = build_analysis_command(config)
        thread = threading.Thread(target=run_analysis_in_thread, args=(command, output_dir), daemon=True)
        thread.start()
        send_json(self, {"message": "已启动批量分析", "command": command})

    def _handle_stop(self) -> None:
        with STATE.lock:
            process = STATE.process
        if process is None:
            send_json(self, {"message": "当前没有运行中的任务"})
            return
        process.terminate()
        send_json(self, {"message": "已请求停止"})

    def _handle_open(self, payload: dict[str, Any]) -> None:
        output_dir = Path(payload.get("output_dir", str(STATE.output_dir)))
        target = payload.get("target", "output")
        paths = {
            "output": output_dir,
            "figures_single": output_dir / "figures_single",
            "figures_summary": output_dir / "figures_summary",
            "compensation": output_dir / "compensation",
            "report": output_dir / "report_summary.txt",
        }
        path = paths.get(target)
        if path is None:
            send_json(self, {"error": "未知目标"}, status=400)
            return
        if not path.exists() and target in {"figures_single", "figures_summary"}:
            matches = sorted(output_dir.rglob(target))
            path = matches[0] if matches else path
        if not path.exists():
            send_json(self, {"error": f"路径不存在：{path}"}, status=404)
            return
        if os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
        send_json(self, {"message": "已打开", "path": str(path)})

    def _send_output_file(self, parsed: urllib.parse.ParseResult) -> None:
        query = urllib.parse.parse_qs(parsed.query)
        output_dir = Path(query.get("output_dir", [str(STATE.output_dir)])[0])
        relative_path = query.get("path", [""])[0]
        path = safe_output_file(output_dir, relative_path)
        if not path.exists() or not path.is_file():
            send_json(self, {"error": "文件不存在"}, status=404)
            return
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def find_free_port(preferred_port: int) -> int:
    for port in range(preferred_port, preferred_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("无法找到可用的本地端口")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动延时干涉拍频分析本地网页界面")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    port = find_free_port(args.port)
    server = ThreadingHTTPServer(("127.0.0.1", port), GuiRequestHandler)
    url = f"http://127.0.0.1:{port}/"
    print(f"本地网页界面已启动：{url}")
    print("关闭此窗口即可停止网页服务。")
    if not args.no_browser and os.environ.get("CODEX_NO_BROWSER") != "1":
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
