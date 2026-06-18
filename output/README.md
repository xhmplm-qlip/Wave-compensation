# 输出目录说明

`output/results/` 保存推荐查看的正式结果，按运行日期、频率、测量方式和分析模式分层。

每个结果目录中：

- `report_summary.txt`：本次处理报告。
- `data_summary/file_quality.csv`：逐文件成功/失败状态和失败原因。
- `data_summary/window_selection.csv`：自动窗口候选和最终选中窗口。
- `figures_summary/`：汇总图。
- `figures_single/`：单文件图，STFT 图已使用更强对比度显示。
- `compensation/`：补偿波形和 AWG 导出 CSV。

`output/reports/` 保存汇总文档，例如补偿结果说明 docx。

`output/archive/` 保存旧运行、验证运行、历史测试输出和清理归档。查最新结果时优先看 `output/results_catalog.csv`。

本次清理归档位置：

- `output/archive/cleanup_20260604/ad_hoc_outputs/`：临时分析、smoke test、格式检查输出。
- `output/archive/cleanup_20260604/stale_packaging/`：旧便携打包产物和打包测试输出。
