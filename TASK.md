# TASK: 1 MHz 调制光源延时干涉拍频批量分析与补偿脚本

## 1. 项目目标

编写一个 Python 脚本，用于批量处理示波器采集的拍频波形 CSV 数据。实验系统为：1550 nm 附近光源受到 1 MHz Ramp 调制，经过两臂长度差为 20 cm 的干涉仪后，两路光产生延时差并在探测器中干涉，探测器输出电拍频信号，示波器采集并保存为 CSV。

脚本需要从拍频信号中提取瞬时拍频 \(f_b(t)\)，反推出光源实际扫频斜率、相对光频变化曲线、波长变化曲线，并根据目标线性扫频关系反推补偿调制电压函数，使补偿后的拍频尽可能接近单一频率。

---

## 2. 输入数据

输入为一个文件夹，包含多组示波器采集的 CSV 文件，默认约 10 组。

默认 CSV 包含两列：

| 列 | 含义 |
|---|---|
| 第 1 列 | 时间，单位默认 s |
| 第 2 列 | 示波器采集到的电压信号 |

脚本应支持：无表头 CSV、有表头 CSV、自动识别或由参数指定时间列和电压列、自动计算采样间隔和采样率、自动跳过空行和 NaN 数据。

---

## 3. 固定实验参数

脚本中需要提供以下可配置参数：

| 参数 | 默认值 | 含义 |
|---|---:|---|
| `center_wavelength_nm` | 1550 | 中心波长 |
| `delta_L_m` | 0.2 | 干涉仪两臂长度差 |
| `group_index` | 1.468 | 光纤群折射率 |
| `mod_freq_Hz` | 1e6 | 调制频率 |
| `high_level_V` | 1.90 | Ramp 高电平 |
| `low_level_V` | 0.730 | Ramp 低电平 |
| `symmetry` | 0.5 | Ramp 对称性 |
| `analysis_mode` | `"up"` | 分析模式 |
| `cycle_index` | 0 | 分析第几个周期 |
| `guard_time_s` | 50e-9 | 半周期两端保护时间 |
| `bandpass_low_Hz` | 30e6 | 带通滤波下限 |
| `bandpass_high_Hz` | 180e6 | 带通滤波上限 |
| `target_beat_freq_Hz` | None | 目标拍频 |
| `num_awg_points` | 16384 | 输出任意波形点数 |

延时差计算公式：

\[
\tau=\frac{n_g \Delta L}{c}
\]

当前默认参数下：

\[
\tau \approx 0.98\ ns
\]

---

## 4. 分析模式

脚本需要支持三种分析模式。

### 4.1 上升半周期模式

只分析调制电压从 Low Level 上升到 High Level 的半个周期，输出正向扫频补偿函数：

\[
V_{\text{comp,up}}(t)
\]

### 4.2 下降半周期模式

只分析调制电压从 High Level 下降到 Low Level 的半个周期，输出反向扫频补偿函数：

\[
V_{\text{comp,down}}(t)
\]

### 4.3 完整周期模式

分别计算上升半周期和下降半周期补偿函数，再拼接成完整周期补偿波形。

不能直接把完整周期混在一起计算，因为探测器输出拍频为绝对频差：

\[
f_b(t)=|\nu(t)-\nu(t-\tau)|
\]

该信号不包含扫频方向信息。

---

## 5. 数据预处理

每组 CSV 读入后，需要完成：

1. 自动识别时间列和电压列；
2. 按时间列排序；
3. 删除 NaN、空值和异常点；
4. 去除直流分量：

\[
V_{\text{ac}}(t)=V_{\text{osc}}(t)-\overline{V_{\text{osc}}}
\]

5. 对电信号做带通滤波；
6. 可选归一化处理，仅用于显示，不影响定量计算。

默认带通滤波范围：

\[
30\ MHz \sim 180\ MHz
\]

该范围需要作为可配置参数保留。

---

## 6. 周期截取

调制频率为 1 MHz，调制周期为：

\[
T=1\ \mu s
\]

半周期为：

\[
T_{\text{half}}=0.5\ \mu s
\]

半周期计算时需要去除两端保护区。例如上升半周期理论范围为：

\[
t_0 \sim t_0+0.5\ \mu s
\]

实际参与补偿计算的范围建议为：

\[
t_0+50\ ns \sim t_0+450\ ns
\]

保护时间通过参数控制：

```python
guard_time_s = 50e-9
```

脚本需要支持：

```python
cycle_index = 0
analysis_mode = "up"      # "up" / "down" / "full"
```

---

## 7. 瞬时拍频提取

脚本需要从示波器电信号中提取瞬时拍频：

\[
f_b(t)
\]

### 7.1 主方法：Hilbert 变换法

对滤波后的拍频信号构造解析信号：

\[
z(t)=V(t)+j\mathcal{H}[V(t)]
\]

提取瞬时相位：

\[
\phi(t)=\text{unwrap}[\arg z(t)]
\]

瞬时拍频：

\[
f_b(t)=\frac{1}{2\pi}\frac{d\phi(t)}{dt}
\]

对提取得到的 \(f_b(t)\) 做平滑处理，例如 Savitzky-Golay 滤波或移动平均。

### 7.2 验证方法：STFT 脊线法

对信号做短时傅里叶变换，提取每个时间窗内最大能量对应频率，得到 STFT 主频脊线。

STFT 结果主要用于验证 Hilbert 法结果是否合理。

---

## 8. 拍频到光频斜率转换

延时干涉模型：

\[
f_b(t)\approx \tau \left|\frac{d\nu(t)}{dt}\right|
\]

因此：

\[
\left|\frac{d\nu(t)}{dt}\right|\approx \frac{f_b(t)}{\tau}
\]

上升半周期：

\[
\frac{d\nu(t)}{dt}=+\frac{f_b(t)}{\tau}
\]

下降半周期：

\[
\frac{d\nu(t)}{dt}=-\frac{f_b(t)}{\tau}
\]

脚本需要根据分析模式自动设置符号。

---

## 9. 光频积分与波长转换

对扫频斜率积分，得到相对光频变化：

\[
\Delta\nu(t)=\int_0^t \frac{d\nu(t)}{dt}dt
\]

积分起点设为：

\[
\Delta\nu(0)=0
\]

中心光频：

\[
\nu_0=\frac{c}{\lambda_0}
\]

实际光频：

\[
\nu(t)=\nu_0+\Delta\nu(t)
\]

对应波长：

\[
\lambda(t)=\frac{c}{\nu(t)}
\]

也可输出小信号近似：

\[
\Delta\lambda(t)\approx -\frac{\lambda_0^2}{c}\Delta\nu(t)
\]

---

## 10. 多组数据批量统计

对所有数据分别处理后，将结果插值到统一时间轴。统一时间轴建议使用所选半周期内的相对时间：

\[
t_{\text{rel}}=0 \sim T_{\text{valid}}
\]

其中：

\[
T_{\text{valid}}=T_{\text{half}}-2t_{\text{guard}}
\]

需要输出统计量：mean、median、std、min、max 和 per-file deviation。

推荐使用中位数曲线作为补偿依据：

\[
f_{b,\text{med}}(t)
\]

---

## 11. 建立调制电压到光频的标定关系

原始驱动电压是已知 Ramp。

上升半周期：

\[
V_{\text{up}}(t)=V_{\text{low}}+\frac{V_{\text{high}}-V_{\text{low}}}{T_{\text{half}}}t
\]

下降半周期：

\[
V_{\text{down}}(t)=V_{\text{high}}-\frac{V_{\text{high}}-V_{\text{low}}}{T_{\text{half}}}t
\]

由此得到实验标定曲线：

\[
\Delta\nu = g(V)
\]

分别保存：

- `calibration_up.csv`
- `calibration_down.csv`

每个标定文件至少包含：

| 列名 | 含义 |
|---|---|
| `time_s` | 相对时间 |
| `drive_voltage_V` | 原始调制电压 |
| `beat_freq_Hz` | 瞬时拍频 |
| `dnu_dt_Hz_per_s` | 光频扫频斜率 |
| `delta_nu_Hz` | 相对光频变化 |
| `delta_lambda_nm` | 相对波长变化 |

---

## 12. 反推补偿调制函数

补偿目标是让拍频变成固定值：

\[
f_{b,\text{target}}
\]

目标光源扫频斜率：

\[
k=\frac{f_{b,\text{target}}}{\tau}
\]

目标线性光频曲线：

\[
\Delta\nu_{\text{target}}(t)=kt
\]

下降半周期：

\[
\Delta\nu_{\text{target}}(t)=-kt
\]

根据标定曲线反函数求补偿电压：

\[
V_{\text{comp}}(t)=g^{-1}[\Delta\nu_{\text{target}}(t)]
\]

推荐使用 PCHIP 单调插值。如果标定曲线不单调，需要先进行单调化处理，或提示用户该半周期不适合直接反函数补偿。

---

## 13. 目标拍频设置

用户可以手动指定：

```python
target_beat_freq_Hz = 90e6
```

如果用户不指定，则默认使用当前半周期中位数拍频曲线的中位值：

\[
f_{b,\text{target}}=\text{median}[f_{b,\text{med}}(t)]
\]

---

## 14. 补偿电压限制

补偿电压必须限制在信号源输出范围内：

\[
0.730\ V \leq V_{\text{comp}}(t)\leq 1.90\ V
\]

如果补偿函数超出范围，脚本需要自动裁剪到上下限，在日志中提示超限比例，标记发生裁剪的时间点，并建议降低目标拍频或缩小有效时间窗口。

---

## 15. 输出补偿波形

需要输出用于任意波形发生器的补偿电压波形：

- `compensation_up.csv`
- `compensation_down.csv`
- `compensation_full_cycle.csv`

补偿文件至少包含：

| 列名 | 含义 |
|---|---|
| `time_s` | 时间 |
| `voltage_V` | 补偿电压 |
| `normalized_value` | 归一化幅值，范围 0 到 1 或 -1 到 1 |
| `target_delta_nu_Hz` | 目标相对光频 |
| `target_beat_freq_Hz` | 目标拍频 |

保留导出格式参数：

```python
export_format = "csv"    # "csv" / "txt" / "arb"
```

具体 SDG6052X 任意波形格式可后续再适配。

---

## 16. 图像输出

每组数据单独输出：原始时域波形图、滤波后波形图、FFT 频谱图、STFT 时频图、Hilbert 瞬时拍频曲线、单组光频变化曲线、单组波长变化曲线。

汇总输出：多组瞬时拍频叠加图、平均/中位数拍频曲线、拍频标准差曲线、多组相对光频变化叠加图、平均/中位数光频变化曲线、\(V-\Delta\nu\) 标定曲线、目标线性光频曲线与实测光频曲线对比、原始 Ramp 电压与补偿电压对比、预测补偿后拍频曲线。

---

## 17. 输出文件夹结构

建议输出结构：

```text
output/
│
├── figures_single/
├── figures_summary/
├── data_single/
├── data_summary/
├── compensation/
└── report_summary.txt
```

---

## 18. 补偿有效性评价指标

补偿前拍频：

\[
f_b(t)
\]

目标拍频：

\[
f_{b,\text{target}}
\]

误差：

\[
e(t)=f_b(t)-f_{b,\text{target}}
\]

需要输出：平均拍频、拍频标准差、最大拍频偏差、相对非线性误差、补偿电压超限比例。

核心指标：

\[
\sigma_f=\text{std}[f_b(t)]
\]

补偿目标是尽可能降低 \(\sigma_f\)。

---

## 19. 注意事项

1. 半周期补偿优先于完整周期补偿；
2. 上升段和下降段必须分开处理；
3. 转折点附近不参与补偿计算；
4. 拍频信号只给出频差绝对值，方向需要由调制波形判断；
5. 补偿结果需要实验迭代验证，不能只依赖一次计算；
6. 如果光源存在迟滞或热响应，静态反函数补偿只能部分改善；
7. 如果补偿电压超出 0.730-1.90 V 范围，说明目标拍频或有效时间窗口需要调整；
8. 不要修改原始 CSV 数据。

---

## 20. 最终脚本应实现的核心功能

1. 批量读取示波器 CSV 数据；
2. 自动计算采样率和采样时间范围；
3. 对每组数据滤波、去直流、截取指定周期或半周期；
4. 提取瞬时拍频 \(f_b(t)\)；
5. 将拍频转换为光源扫频斜率 \(d\nu/dt\)；
6. 积分得到相对光频变化 \(\Delta\nu(t)\)；
7. 转换得到波长变化 \(\Delta\lambda(t)\)；
8. 对多组结果进行对齐、平均和中位数统计；
9. 建立调制电压 \(V\) 与相对光频 \(\Delta\nu\) 的标定曲线；
10. 根据目标拍频反推出补偿电压函数 \(V_{\text{comp}}(t)\)；
11. 输出补偿波形文件；
12. 输出所有分析图像、处理数据和汇总报告。
