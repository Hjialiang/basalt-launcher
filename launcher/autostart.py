"""Basalt 启动器：Windows 开机自启（HKCU\\...\\Run，不需要管理员）。"""
from __future__ import annotations

import sys
from pathlib import Path

from . import settings as cfg

VALUE_NAME = "BasaltLauncher"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_PY = cfg.APP_DIR / "app.py"   # 源码形态用；exe 形态直接登记 exe 本身


def _winreg():
    import winreg  # 只在 Windows 上可用
    return winreg


def pythonw_for(settings: dict) -> str:
    """优先用配置里 Python 同目录的 pythonw.exe（不弹控制台）。"""
    py = Path(settings.get("python") or sys.executable)
    cand = py.with_name("pythonw.exe")
    return str(cand if cand.exists() else py)


def command(settings: dict) -> str:
    """注册表里写的命令行：开机自启默认最小化到系统托盘。"""
    if cfg.FROZEN:
        parts = [f'"{sys.executable}"']
    else:
        parts = [f'"{pythonw_for(settings)}"', f'"{APP_PY}"']
    if settings.get("autostart_hidden", True):
        # --autostart 现在启动隐藏的 WebView2 窗口 + 系统托盘图标（不是纯后台进程）
        parts.append("--autostart")
    return " ".join(parts)


def current() -> str:
    """当前注册表里登记的命令；没有则空串。"""
    if sys.platform != "win32":
        return ""
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return str(value)
    except FileNotFoundError:
        return ""
    except OSError:
        return ""


def enabled() -> bool:
    return bool(current())


def apply(settings: dict) -> tuple[bool, str]:
    """按设置写/删自启项，返回 (是否启用, 说明)。"""
    if sys.platform != "win32":
        return False, "只有 Windows 支持开机自启"
    winreg = _winreg()
    want = bool(settings.get("autostart"))
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if want:
                cmd = command(settings)
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, f"已开启开机自启：{cmd}"
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
            return False, "已关闭开机自启"
    except OSError as exc:
        return enabled(), f"写入开机自启失败：{exc}"
