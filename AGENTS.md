# AGENTS.md

## 项目命名

- 项目对外名称统一使用 `Wave Compensation`，仓库名统一使用 `wave-compensation`。
- 不要再使用 `Laser Compensation` 作为项目名、仓库名或新功能名称。
- 现有 `analyze_laser_compensation*.py` 文件名暂作为兼容入口保留；除非进行专门的版本化迁移，不要仅为改名破坏已有运行命令。

## 项目背景

本项目用于分析 1550 nm 调制光源经过 20 cm 延时干涉仪后的电拍频信号。输入数据为示波器采集的 CSV 波形文件。目标是批量提取瞬时拍频、反推出光源实际扫频曲线，并生成用于任意波形发生器的补偿调制电压波形。

## 开发规则

- 使用 Python。
- 不要修改 `data_raw/` 中的原始 CSV 文件。
- 所有处理结果输出到 `output/` 文件夹。
- 处理数据输出到 `output/data_single/` 和 `output/data_summary/`。
- 图像输出到 `output/figures_single/` 和 `output/figures_summary/`。
- 补偿波形输出到 `output/compensation/`。
- 代码中关键实验参数必须集中放在脚本开头，便于修改。
- 代码注释使用中文。
- 变量名尽量清晰，不要使用难以理解的缩写。
- 在正式处理前，先检查 CSV 文件列结构、采样率和时间范围。
- 如果 CSV 格式不确定，不要硬编码，优先写成可配置参数。
- 如果某个参数不确定，在代码中保留默认值并写清楚注释。
- 完成脚本后，至少使用一个 CSV 文件试运行。
- 如果运行报错，先修复报错，再给出最终脚本。
- 不要删除已有输出，除非用户明确要求。
- 不要把完整周期的上升段和下降段混在一起计算补偿。
- 上升半周期和下降半周期需要分别处理。
- 转折点附近默认不参与补偿计算。
- 版本号是本项目的总原则：以后每次修改 Python 脚本或会影响分析流程的项目代码时，必须自动推进脚本版本号。
- 核心分析脚本放在 `scripts/` 中，文件名格式为 `analyze_laser_compensation_v.X.Y.Z.py`，例如 `analyze_laser_compensation_v.0.0.1.py`。
- 修改核心分析脚本时，不要直接覆盖旧版本；先复制最新版本为下一个版本号，默认推进补丁号，例如 `v.0.0.1` 到 `v.0.0.2`，再在新版本上修改。
- 修改版本化脚本后，必须同步更新根目录 `analyze_laser_compensation.py` 兼容入口中的 `LATEST_ANALYSIS_SCRIPT` 和 `LATEST_ANALYSIS_VERSION`。
- 仅整理数据、归档输出或修改说明文档时，不需要新建脚本版本；但如果文档修改伴随脚本行为变化，仍需推进版本号。

## 推荐项目结构

```text
wave_compensation_project/
│
├── data_raw/
│   ├── 052501.csv
│   ├── 052502.csv
│   └── ...
│
├── analyze_laser_compensation.py      # 兼容入口，加载 scripts/ 中最新版本
├── scripts/
│   └── analyze_laser_compensation_v.0.0.1.py
├── TASK.md
├── AGENTS.md
├── README.md
├── requirements.txt
└── output/
```

## 脚本要求

主脚本建议命名为：

```text
analyze_laser_compensation.py
```

脚本需要支持命令行运行：

```bash
python analyze_laser_compensation.py
```

也可以支持参数：

```bash
python analyze_laser_compensation.py --input data_raw --output output --mode up
```

其中 `--mode` 可选：

```text
up
down
full
```

## 输出要求

脚本运行完成后，应生成：

- 单组数据处理结果；
- 多组数据统计结果；
- 拍频曲线；
- 光频变化曲线；
- 波长变化曲线；
- 标定曲线；
- 补偿电压曲线；
- 可导入任意波形发生器的补偿波形 CSV；
- 汇总报告 `report_summary.txt`。

## 核心物理关系

延时差：

\[
\tau=\frac{n_g \Delta L}{c}
\]

拍频与光频扫频斜率关系：

\[
f_b(t)\approx \tau \left|\frac{d\nu(t)}{dt}\right|
\]

上升半周期：

\[
\frac{d\nu(t)}{dt}=+\frac{f_b(t)}{\tau}
\]

下降半周期：

\[
\frac{d\nu(t)}{dt}=-\frac{f_b(t)}{\tau}
\]

相对光频：

\[
\Delta\nu(t)=\int_0^t \frac{d\nu(t)}{dt}dt
\]

波长：

\[
\lambda(t)=\frac{c}{\nu_0+\Delta\nu(t)}
\]

补偿电压：

\[
V_{\text{comp}}(t)=g^{-1}[\Delta\nu_{\text{target}}(t)]
\]

## 实现优先级

第一优先级：

1. 批量读取 CSV；
2. 带通滤波；
3. Hilbert 法提取瞬时拍频；
4. 截取上升半周期；
5. 积分得到光频变化；
6. 输出汇总曲线和补偿电压。

第二优先级：

1. 支持下降半周期；
2. 支持完整周期拼接；
3. 增加 STFT 脊线验证；
4. 增加异常数据筛查；
5. 增加补偿后预测结果。

第三优先级：

1. 增加 SDG6052X 专用任意波形导出格式；
2. 增加图形化界面；
3. 增加迭代补偿流程。
