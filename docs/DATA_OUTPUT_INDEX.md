# 数据与输出目录索引

整理时间：2026-05-27

## 推荐入口

- 原始数据清晰副本：`data/raw/`
- 原始数据目录表：`data/raw_catalog.csv`
- 推荐分析结果：`output/results/`
- 推荐结果目录表：`output/results_catalog.csv`
- 旧结果归档：`output/archive/`
- 旧结果归档表：`output/archive_catalog.csv`

## 原始数据结构

```text
data/raw/
├── 2007-05-23/
│   ├── 1MHz/default/
│   └── 5MHz/default/
└── 2007-05-24/
    └── 5MHz/
        ├── filter/
        └── none/
```

说明：`data/raw/` 是按文件时间、频率和测量方式整理出的清晰副本；`data_raw/` 中的原始 CSV 保留不动，便于回溯。

## 当前推荐结果

```text
output/results/2026-05-27/5MHz/filter/highbeat_up/
output/results/2026-05-27/5MHz/none/highbeat_up/
```

每个结果目录内仍保持脚本标准结构：

```text
data_single/
data_summary/
figures_single/
figures_summary/
compensation/
report_summary.txt
```

## 旧输出归档

```text
output/archive/codex_verification_runs/
output/archive/legacy_root_outputs/
output/archive/legacy_test_outputs/
output/archive/previous_two_case_runs/
```

归档目录只用于保留历史运行结果；后续查找和对比建议优先看 `output/results/`。
