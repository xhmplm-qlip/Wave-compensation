# Laser Compensation Analysis

本项目用于处理 1 MHz 调制光源经过 20 cm 延时干涉仪后的示波器拍频数据，并生成用于线性化扫频的补偿调制波形。

## 实验模型

光源受到 Ramp 调制后，实际光频为：

\[
\nu(t)
\]

经过长度差为 20 cm 的干涉仪后，探测器输出拍频：

\[
f_b(t)=|\nu(t)-\nu(t-\tau)|
\]

当延时 \(\tau\) 较小时：

\[
f_b(t)\approx \tau \left|\frac{d\nu(t)}{dt}\right|
\]

因此，可以通过拍频反推光源实际扫频斜率，并积分得到相对光频变化曲线。

## 项目目标

1. 批量读取多组示波器 CSV；
2. 提取瞬时拍频；
3. 反推出光源扫频斜率；
4. 积分得到光频和波长变化曲线；
5. 建立调制电压到光频的标定曲线；
6. 反推补偿电压波形；
7. 输出可用于任意波形发生器的补偿波形。

## 文件说明

| 文件 | 作用 |
|---|---|
| `TASK.md` | 完整脚本需求描述 |
| `AGENTS.md` | Codex 项目开发规则 |
| `requirements.txt` | Python 依赖库 |
| `analyze_laser_compensation.py` | 兼容入口，自动加载 `scripts/` 中最新版本脚本 |
| `scripts/` | 版本化 Python 脚本，例如 `analyze_laser_compensation_v.0.0.1.py` |
| `docs/` | 项目布局说明、数据输出索引和历史提示词 |
| `tools/` | 打包模板等辅助材料 |
| `data_raw/` | 放置原始 CSV 数据 |
| `data/` | 整理后的原始数据副本和目录表 |
| `output/` | 保存脚本输出结果 |

## 推荐运行方式

安装依赖：

```bash
pip install -r requirements.txt
```

运行脚本：

```bash
python analyze_laser_compensation.py
```

或指定参数：

```bash
python analyze_laser_compensation.py --input data_raw --output output --mode up
```

其中 `--mode` 可选：

```text
up
down
full
```

## 数据要求

CSV 默认包含两列：

1. 时间，单位 s；
2. 示波器电压，单位 V。

如果 CSV 有表头，脚本应能自动识别或通过参数指定。

## 注意事项

- 优先做半周期补偿；
- 上升段和下降段分开处理；
- 转折点附近不参与补偿计算；
- 补偿波形需要实验迭代验证；
- 不要修改 `data_raw/` 中的原始数据。
- 后续修改核心分析脚本时，在 `scripts/` 中新增带版本号的脚本文件，例如 `analyze_laser_compensation_v.0.0.2.py`，再更新根目录兼容入口。
