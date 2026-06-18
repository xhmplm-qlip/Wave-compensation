# 项目目录布局

当前推荐布局：

```text
波形补偿/
├── analyze_laser_compensation.py        # 兼容入口，调用 scripts/ 中最新版本
├── laser_compensation_web_gui.py        # 本地网页界面
├── run_batch_up.bat
├── run_gui.bat
├── requirements.txt
├── AGENTS.md
├── TASK.md
├── README.md
├── data_raw/                            # 原始 CSV，不修改
├── data/                                # 整理后的原始数据副本与目录表
├── scripts/                             # 版本化脚本
├── docs/                                # 说明文档和历史提示词
├── tools/                               # 打包模板等工具材料
└── output/
    ├── results/                         # 正式推荐分析结果
    ├── reports/                         # 汇总报告文档
    └── archive/                         # 旧输出、验证输出和清理归档
```

清理原则：

- `data_raw/` 原始 CSV 不移动、不删除。
- `data/raw/` 是整理副本，保留用于批量处理。
- 正式结果放入 `output/results/`。
- 临时验证、格式检查、旧打包产物放入 `output/archive/`。
- Python 缓存、Matplotlib 缓存可以直接删除，运行时会自动再生成。

版本原则：

- 后续修改 Python 脚本或影响分析流程的代码时，自动复制最新版本脚本并推进版本号。
- 根目录 `analyze_laser_compensation.py` 始终指向 `scripts/` 中最新版本。
