"""Basalt 启动器：自动寻找可用的服务端 Python。

顺序：设置里的手动覆盖 → 应用目录/引擎目录的 .venv → PATH 上的 python → py 启动器
→ 注册表安装记录 → 常见安装目录 → 应用目录旁边的 venv。
优先选「依赖齐全」的那个，其次选能跑的，最后才报错。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import settings as cfg

CACHE_TTL = 300
DEPS = "numpy,jinja2,regex,yaml,tqdm,PIL,pypdf,psutil"

_cache: dict = {"at": 0.0, "result": None}
_probed: dict = {}


def _run(exe: str, args: list[str], timeout: float = 15.0) -> tuple[int, str]:
    try:
        proc = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout,
                              creationflags=0x08000000 if os.name == "nt" else 0)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:      # noqa: BLE001
        return 1, str(exc)


def _candidate_paths() -> list[tuple[str, str]]:
    """[(路径, 来源说明)]，按可信度排序。"""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(path: str, source: str) -> None:
        if not path:
            return
        try:
            key = str(Path(path).resolve()).lower()
        except OSError:
            key = path.lower()
        if key in seen or not Path(path).exists():
            return
        seen.add(key)
        found.append((str(Path(path)), source))

    current = cfg.load()
    try:
        engine_dir = cfg.resolve_engine_dir(current)
    except Exception:      # noqa: BLE001
        engine_dir = Path(current.get("engine_dir") or "")
    # 引擎自带的 .venv（uv sync 生成，版本按 uv.lock）优先
    add(str(engine_dir / ".venv" / "Scripts" / "python.exe"), "引擎目录下的 .venv")

    override = (current.get("python") or "").strip()
    if override:
        add(override, "设置里的手动指定")

    # 启动器自带的运行时（安装包形态：<启动器>\runtime\python）
    add(str(cfg.APP_DIR / "runtime" / "python" / "Scripts" / "python.exe"), "启动器自带的 Python")

    for venv in (cfg.APP_DIR / ".venv", Path(current.get("engine_dir") or "") / ".venv"):
        add(str(venv / "Scripts" / "python.exe"), "应用/引擎目录下的 .venv")

    for name in ("python", "python3"):
        exe = shutil.which(name)
        if exe:
            add(exe, "PATH")

    if os.name == "nt":
        code, out = _run("py", ["-3", "-c", "import sys; print(sys.executable)"], timeout=10)
        if code == 0 and out.strip():
            add(out.strip().splitlines()[-1], "py 启动器")

        try:
            import winreg

            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for bit in ("SOFTWARE\\Python\\PythonCore", ):
                    try:
                        with winreg.OpenKey(root, bit) as key:
                            for i in range(winreg.QueryInfoKey(key)[0]):
                                version = winreg.EnumKey(key, i)
                                try:
                                    with winreg.OpenKey(key, f"{version}\\InstallPath") as inst:
                                        base = winreg.QueryValue(inst, None)
                                        add(str(Path(base) / "python.exe"), f"注册表 {version}")
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except Exception:      # noqa: BLE001
            pass

        local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python"
        if local.exists():
            for child in sorted(local.glob("Python3*")):
                add(str(child / "python.exe"), "LOCALAPPDATA 安装目录")

        # 应用目录旁边常见的 venv（例如 <上级目录>\basalt-venv）
        parent = cfg.APP_DIR.parent
        try:
            for child in sorted(parent.iterdir()):
                if child.is_dir() and "venv" in child.name.lower():
                    add(str(child / "Scripts" / "python.exe"), f"相邻目录 {child.name}")
        except OSError:
            pass

    return found


def inspect(path: str) -> dict:
    """跑一次：版本 + 依赖是否齐全（结果缓存 10 分钟）。"""
    key = str(Path(path)).lower()
    now = time.time()
    hit = _probed.get(key)
    if hit and now - hit["at"] < 600:
        return hit["info"]

    info = {"path": path, "runnable": False, "deps_ok": False, "version": "", "missing": ""}
    code, out = _run(path, ["-c", "import sys; print(sys.version.split()[0])"], timeout=20)
    if code == 0 and out.strip():
        info["runnable"] = True
        info["version"] = out.strip().splitlines()[-1]

    code, out = _run(path, ["-c", f"import {DEPS.replace(',', ', ')}; print('ok')"], timeout=40)
    if code == 0 and "ok" in out:
        info["deps_ok"] = True
    else:
        text = out.strip().splitlines()[-1] if out.strip() else "导入失败"
        info["missing"] = text[:120]

    _probed[key] = {"at": now, "info": info}
    return info


def invalidate() -> None:
    """清空探测缓存：刚装完依赖或新建了 venv 后需要立即重新检测。"""
    _probed.clear()
    _cache.update({"at": 0.0, "result": None})


def resolve(force: bool = False) -> dict:
    """挑一个能用的 Python：优先依赖齐全，其次能运行。"""
    now = time.time()
    if not force and _cache["result"] and now - _cache["at"] < CACHE_TTL:
        return _cache["result"]

    candidates = _candidate_paths()
    best = None
    fallback = None
    for path, source in candidates:
        info = inspect(path)
        info = dict(info, source=source)
        if info["runnable"] and info["deps_ok"]:
            best = info
            break
        if info["runnable"] and fallback is None:
            fallback = info

    result = best or fallback or {
        "path": "", "source": "", "runnable": False, "deps_ok": False,
        "version": "", "missing": "", "candidates": [],
    }
    result["candidates"] = [{"path": p, "source": s} for p, s in candidates]
    _cache.update({"at": now, "result": result})
    return result


def effective(settings: dict | None = None) -> str:
    """给引擎用的 python 路径：引擎自带 .venv 优先，其次手动覆盖，最后自动探测。"""
    settings = settings if settings is not None else cfg.load()
    try:
        engine_python = cfg.resolve_engine_dir(settings) / ".venv" / "Scripts" / "python.exe"
        if engine_python.is_file():
            return str(engine_python)
    except OSError:
        pass
    override = (settings.get("python") or "").strip()
    if override and Path(override).exists():
        return override
    found = resolve().get("path", "")
    if found:
        return found
    # 冻结成 exe 后 sys.executable 是启动器自己，不能当引擎的 Python
    return "" if cfg.FROZEN else (sys.executable or "")
