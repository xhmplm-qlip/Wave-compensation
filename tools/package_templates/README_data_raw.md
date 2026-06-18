# data_raw 数据放置说明

把采集到的 CSV 文件放在这里。

推荐按调制频率建立子文件夹，例如：

```text
data_raw/
  1 MHz/
    sample_001.csv
    sample_002.csv
  5 MHz/
    sample_001.csv
    sample_002.csv
```

运行后结果会输出到：

```text
output/1 MHz/
output/5 MHz/
```

也可以把 CSV 直接放在 `data_raw/` 下，此时结果会直接输出到 `output/`。
