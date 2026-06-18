# 脚本版本管理

核心分析脚本从现在开始放在本目录，并在文件名后追加版本号：

```text
analyze_laser_compensation_v.0.0.1.py
```

后续每次修改核心分析脚本或会影响分析流程的项目代码时，新建下一个版本文件，例如：

```text
analyze_laser_compensation_v.0.0.2.py
analyze_laser_compensation_v.0.1.0.py
```

根目录 `analyze_laser_compensation.py` 只作为兼容入口，负责加载最新版本文件。更新版本时，必须同步修改入口文件中的 `LATEST_ANALYSIS_SCRIPT` 和 `LATEST_ANALYSIS_VERSION`。

辅助脚本可以保留原名；如果辅助脚本也发生功能性修改，同样按 `脚本名_v.版本号.py` 保存新版本。

版本推进规则：

- 默认推进补丁号：`v.0.0.1` 到 `v.0.0.2`。
- 较大的功能调整可以推进次版本号：`v.0.0.2` 到 `v.0.1.0`。
- 仅整理数据、归档输出或修改说明文档时，不需要新建脚本版本。
