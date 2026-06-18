# 激光波形补偿脚本便携运行说明

本压缩包用于在另一台 Windows 电脑上运行激光拍频分析、补偿波形生成和本地图形界面。

## 1. 运行环境

另一台电脑需要安装 Python 3.10 或更新版本。

安装 Python 时建议勾选：

```text
Add python.exe to PATH
```

如果已经安装但双击脚本提示找不到 Python，可以在安装程序里选择 Modify，确认启用 PATH 相关选项。

## 2. 第一次使用

双击：

```text
install_requirements.bat
```

它会安装脚本需要的依赖：

```text
numpy
pandas
scipy
matplotlib
```

## 3. 放置数据

推荐按调制频率建立子文件夹：

```text
data_raw/
  1 MHz/
    xxx.csv
    yyy.csv
  5 MHz/
    xxx.csv
    yyy.csv
```

文件夹名可写成 `1 MHz`、`1MHz`、`5 MHz`、`500 kHz` 等形式，脚本会自动识别频率。

也可以把 CSV 直接放在 `data_raw/` 下，此时会作为一个数据集处理。

## 4. 使用图形界面

双击：

```text
run_gui.bat
```

浏览器会打开本地页面，可设置输入目录、输出目录、分析模式、窗口检测和 STFT 参数。

## 5. 直接批量生成上升半周期补偿

双击：

```text
run_batch_up.bat
```

默认读取：

```text
data_raw/
```

默认输出：

```text
output/
```

如果 `data_raw/` 下有多个频率子文件夹，输出会按同名子文件夹分开：

```text
output/
  1 MHz/
    compensation/
      easywave_up_full_cycle.csv
  5 MHz/
    compensation/
      easywave_up_full_cycle.csv
```

EasyWave 应导入每个频率子目录中的：

```text
output/<频率文件夹>/compensation/easywave_up_full_cycle.csv
```

如果 CSV 直接放在 `data_raw/` 下，则导入：

```text
output/compensation/easywave_up_full_cycle.csv
```

## 6. 命令行运行

```powershell
python .\analyze_laser_compensation.py --input .\data_raw --output .\output --mode up --window-mode auto
```

常用参数：

```text
--mode up                         只处理上升半周期
--window-mode auto                自动检测捕获窗口
--window-mode manual              手动指定捕获窗口
--manual-window-start-s 0.0       手动窗口起点，单位 s
--manual-window-end-s 5e-7        手动窗口终点，单位 s
--mod-freq 1e6                    手动指定调制频率，单位 Hz
```

## 7. 文件说明

```text
data_raw/                         原始 CSV 数据，脚本不会修改
output/                           运行后自动生成的输出目录
analyze_laser_compensation.py     核心分析脚本
laser_compensation_web_gui.py     本地网页图形界面
requirements.txt                  Python 依赖列表
install_requirements.bat          首次安装依赖
run_gui.bat                       启动图形界面
run_batch_up.bat                  批量生成上升半周期补偿
run_batch_full.bat                批量运行完整模式
```

