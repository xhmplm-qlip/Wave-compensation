# 数据目录说明

`data/raw/` 是按时间、频率、测量方式整理出的原始 CSV 副本，便于查找和后续批处理。原始来源 `data_raw/` 没有被移动或删除。

快速定位：

- `data/raw_catalog.csv`：每个 CSV 的来源路径、整理后路径、频率、测量方式和文件时间。
- `data/raw/2007-05-23/1MHz/default/`：1 MHz 默认测量。
- `data/raw/2007-05-23/5MHz/default/`：5 MHz 默认测量。
- `data/raw/2007-05-24/5MHz/filter/`：5 MHz filter 测量。
- `data/raw/2007-05-24/5MHz/none/`：5 MHz none 测量。
