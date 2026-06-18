# -*- coding: utf-8 -*-
"""兼容入口：加载 scripts/ 中最新的版本化分析脚本。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


LATEST_ANALYSIS_SCRIPT = (
    Path(__file__).resolve().parent
    / "scripts"
    / "analyze_laser_compensation_v.0.0.1.py"
)
LATEST_ANALYSIS_VERSION = "v.0.0.1"
_VERSION_MODULE_NAME = "analyze_laser_compensation_v_0_0_1"


def _load_latest_module():
    """按文件路径加载最新版本脚本，保留旧命令行入口不变。"""
    if not LATEST_ANALYSIS_SCRIPT.exists():
        raise FileNotFoundError(f"找不到最新分析脚本：{LATEST_ANALYSIS_SCRIPT}")
    spec = importlib.util.spec_from_file_location(
        _VERSION_MODULE_NAME,
        LATEST_ANALYSIS_SCRIPT,
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载分析脚本：{LATEST_ANALYSIS_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_VERSION_MODULE_NAME] = module
    spec.loader.exec_module(module)
    return module


_latest_module = _load_latest_module()

for _name in dir(_latest_module):
    if not _name.startswith("__"):
        globals()[_name] = getattr(_latest_module, _name)


def main() -> None:
    """运行最新版本脚本的 main。"""
    _latest_module.main()


if __name__ == "__main__":
    main()
