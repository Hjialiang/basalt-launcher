"""自检卡片的一键修复：Python 依赖 / CUDA 运行库。"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import pyenv
from . import settings as cfg

STATE: dict = {
    "running": False, "target": "", "phase": "idle", "log": [], "error": "", "done": False,
    "progress": 0, "status": "",
}
_LOCK = threading.Lock()
CUDA_ROOT = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
CUDA_DLLS = ("cublas64_13.dll", "cublasLt64_13.dll")


def status() -> dict:
    with _LOCK:
        return {**STATE, "log": list(STATE["log"])}


def _log(msg: str) -> None:
    with _LOCK:
        STATE["log"].append(time.strftime("%H:%M:%S ") + msg)
        STATE["log"] = STATE["log"][-60:]
    print("[fix]", msg, flush=True)


def _progress(percent: int, status: str) -> None:
    with _LOCK:
        STATE["progress"] = max(0, min(100, int(percent)))
        STATE["status"] = status
    print(f"[fix] {percent}% {status}", flush=True)


def _set(**kwargs) -> None:
    with _LOCK:
        STATE.update(kwargs)


def start(target: str, settings: dict) -> tuple[bool, str]:
    with _LOCK:
        if STATE["running"]:
            return False, "已有修复任务在运行"
        STATE.update(running=True, target=target, phase="start", log=[], error="", done=False,
                     progress=0, status="准备中")
    threading.Thread(target=_worker, args=(target, dict(settings or {})), daemon=True).start()
    return True, "已开始"


def _worker(target: str, settings: dict) -> None:
    try:
        if target == "python":
            _fix_python(settings)
        elif target == "cuda":
            _fix_cuda(settings)
        else:
            raise RuntimeError("未知的修复项")
        _progress(100, "完成")
        _set(running=False, phase="done", done=True)
    except Exception as exc:      # noqa: BLE001
        _log(f"失败：{exc}")
        _set(running=False, phase="error", done=True, error=str(exc), status=str(exc))


def _run(cmd: list[str], timeout: float, cwd: str | None = None) -> tuple[int, str]:
    flags = 0x08000000 if os.name == "nt" else 0
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=flags,
                              cwd=cwd)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:      # noqa: BLE001
        return 1, str(exc)


def _has_winget() -> bool:
    return bool(shutil.which("winget"))


def _winget_install(package: str, timeout: float) -> tuple[int, str]:
    return _run(["winget", "install", "--id", package, "-e", "--silent",
                 "--accept-package-agreements", "--accept-source-agreements",
                 "--disable-interactivity"], timeout)


def _tail(text: str, limit: int = 1200) -> str:
    text = (text or "").strip()
    return text[-limit:]


# ---------------- CUDA ----------------
def find_cublas_dir() -> Path | None:
    """找一个同时有 cublas64_13.dll / cublasLt64_13.dll 的目录。"""
    candidates: list[Path] = []
    env = os.environ.get("CUDA_PATH")
    if env:
        candidates += [Path(env) / "bin" / "x64", Path(env) / "bin"]
    if CUDA_ROOT.is_dir():
        for ver in sorted(CUDA_ROOT.glob("v13*"), reverse=True):
            candidates += [ver / "bin" / "x64", ver / "bin"]
    for part in (os.environ.get("PATH") or "").split(os.pathsep):
        if part:
            candidates.append(Path(part))
    for d in candidates:
        try:
            if all((d / name).is_file() for name in CUDA_DLLS):
                return d
        except OSError:
            continue
    return None


def _path_has(directory: Path) -> bool:
    want = str(directory).rstrip("\\").lower()
    for part in (os.environ.get("PATH") or "").split(os.pathsep):
        if part and str(Path(part)).rstrip("\\").lower() == want:
            return True
    return False


def _persist_user_path(directory: Path) -> None:
    """把目录加进当前进程和用户的 PATH（新启动的引擎就能找到 DLL）。"""
    os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
    if os.name != "nt":
        return
    script = (
        "$d = $env:BASALT_FIX_DIR\n"
        "$cur = [Environment]::GetEnvironmentVariable('Path','User')\n"
        "$parts = @()\n"
        "if ($cur) { $parts = @($cur -split ';' | Where-Object { $_ }) }\n"
        "$norm = @($parts | ForEach-Object { $_.TrimEnd('\\').ToLower() })\n"
        "if ($norm -notcontains $d.TrimEnd('\\').ToLower()) {\n"
        "  $parts += $d\n"
        "  [Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'User')\n"
        "  Write-Output 'ADDED'\n"
        "} else { Write-Output 'PRESENT' }\n"
    )
    os.environ["BASALT_FIX_DIR"] = str(directory)
    try:
        code, out = _run(["powershell", "-NoProfile", "-Command", script], 60)
    finally:
        os.environ.pop("BASALT_FIX_DIR", None)
    _log("用户 PATH：" + ("已加入" if "ADDED" in out else "已存在" if "PRESENT" in out else _tail(out, 200)))


def _fix_cuda(settings: dict) -> None:
    _progress(8, "检查 CUDA 运行库")
    _log("检查 CUDA 13 运行库（cuBLAS）…")
    directory = find_cublas_dir()
    if directory:
        _log(f"已找到 {directory}")
        if not _path_has(directory):
            _progress(70, "写入 PATH")
            _log("目录不在 PATH 上，正在加入…")
            _persist_user_path(directory)
        else:
            _progress(90, "已就绪")
            _log("已经在 PATH 上，无需修复")
        _log("完成：重新启动引擎即可")
        return

    if not _has_winget():
        raise RuntimeError("没找到 winget，请手动安装 CUDA 13 工具包（需要 cublas64_13.dll）")
    _progress(20, "安装 CUDA 工具包（winget，约 3 GB）")
    _log("没有找到 CUDA 13 的 cuBLAS，开始用 winget 安装 NVIDIA CUDA Toolkit（体积较大，请耐心等待）…")
    code, out = _winget_install("Nvidia.CUDA", timeout=2400)
    _log(_tail(out, 800))
    if code != 0:
        raise RuntimeError("winget 安装失败，请手动安装 CUDA 13 工具包")
    directory = find_cublas_dir()
    if not directory:
        # 安装器可能装在别处，再扫一遍常见版本目录
        for ver in sorted(CUDA_ROOT.glob("v13*"), reverse=True):
            for sub in ("bin/x64", "bin"):
                cand = ver / sub
                if all((cand / n).is_file() for n in CUDA_DLLS):
                    directory = cand
                    break
    if not directory:
        raise RuntimeError("安装完成但没找到 cublas64_13.dll，可能需要重启电脑后再试")
    _progress(90, "写入 PATH")
    _persist_user_path(directory)
    _log("完成：CUDA 运行库已就绪，重新启动引擎即可")


# ---------------- Python ----------------
# pip 包名（和 pyenv.DEPS 的导入名不同：yaml -> pyyaml，PIL -> pillow）
PIP_DEPS = ["numpy", "jinja2", "markupsafe", "regex", "pyyaml", "tqdm",
            "pillow", "pypdf", "psutil"]


def _pip_install(python: str, settings: dict, allow_user: bool = True) -> None:
    # 引擎目录可能指向 engines 仓库根，requirements.txt 在具体版本目录里
    engine = cfg.resolve_engine_dir(settings)
    req = engine / "requirements.txt"
    base = [python, "-m", "pip", "install", "--disable-pip-version-check",
            "--upgrade", "--no-input"]
    if req.is_file():
        _log(f"安装引擎依赖：{req}")
        cmd = base + ["-r", str(req)]
    else:
        _log("引擎目录里没有 requirements.txt，改为安装：" + ", ".join(PIP_DEPS))
        cmd = base + PIP_DEPS
    code, out = _run(cmd, timeout=1800)
    if code != 0 and allow_user:
        _log("普通安装失败，改用 --user 重试…")
        code, out = _run(cmd + ["--user"], timeout=1800)
    _log(_tail(out, 800))
    if code != 0:
        text = (out or "").lower()
        if "externally-managed" in text or "managed by uv" in text:
            raise RuntimeError("这个 Python 由 uv 管理，不能直接装包")
        raise RuntimeError("pip 安装依赖失败，请检查网络或使用代理")


def _make_venv(base_python: str) -> str:
    """给引擎依赖建一个独立环境（uv 管理的 Python 不允许直接装包）。"""
    venv_dir = cfg.APP_DIR / ".venv"
    venv_python = venv_dir / "Scripts" / "python.exe"
    if venv_python.is_file():
        _log(f"复用独立环境：{venv_dir}")
        return str(venv_python)
    _log(f"创建独立 Python 环境：{venv_dir}")
    code, out = _run([base_python, "-m", "venv", str(venv_dir)], 300)
    if code != 0 or not venv_python.is_file():
        uv = shutil.which("uv")
        if uv:
            _log("python -m venv 不可用，改用 uv venv")
            code, out = _run([uv, "venv", "--python", base_python, str(venv_dir)], 300)
    if code != 0 or not venv_python.is_file():
        raise RuntimeError("创建独立 Python 环境失败：" + _tail(out, 300))
    code, out = _run([str(venv_python), "-m", "pip", "--version"], 120)
    if code != 0:
        raise RuntimeError("独立环境里没有 pip：" + _tail(out, 300))
    return str(venv_python)


def _find_uv(base_python: str = "") -> str:
    uv = shutil.which("uv")
    if uv:
        return uv
    if base_python:
        for name in ("uv.exe", "uv"):
            cand = Path(base_python).parent / name
            if cand.is_file():
                return str(cand)
    return ""


def _engine_pins(engine: Path) -> dict[str, str]:
    """`pyproject.toml` 的 [project] dependencies 里写死的版本。"""
    pyproject = engine / "pyproject.toml"
    if not pyproject.is_file():
        return {}
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return {}
    match = re.search(r"(?ms)^\[project\].*?^dependencies\s*=\s*\[(.*?)^\]", text)
    if not match:
        return {}
    return {name.replace("-", "_"): ver
            for name, ver in re.findall(r'"([A-Za-z0-9_.-]+)==([^"]+)"', match.group(1))}


def _fix_python_uv(engine: Path, settings: dict) -> str:
    """引擎带 uv.lock：优先 uv sync 到引擎自己的 .venv；不行就 pip 按 pyproject 版本装。"""
    _progress(10, "准备引擎环境")
    base = pyenv.resolve(force=True).get("path") or ""
    if not base:
        base = "" if cfg.FROZEN else sys.executable
    venv_dir = engine / ".venv"
    venv_python = venv_dir / "Scripts" / "python.exe"
    uv = _find_uv(base)
    if not uv and base and Path(base).exists():
        _log("没有找到 uv，尝试用 pip 安装 uv…")
        code, out = _run([base, "-m", "pip", "install", "--upgrade",
                          "--disable-pip-version-check", "uv"], 600)
        _log(_tail(out, 400))
        uv = _find_uv(base)
    synced = False
    if uv:
        _progress(35, "uv sync（按 uv.lock 安装依赖）")
        _log(f"在引擎目录执行 uv sync：{engine}")
        code, out = _run([uv, "sync"], 300, cwd=str(engine))
        _log(_tail(out, 800))
        synced = code == 0 and venv_python.is_file()
        if not synced:
            _log("uv sync 未成功，改用 pip 按 pyproject.toml 的版本安装…")
    else:
        _log("没有 uv，改用 pip 按 pyproject.toml 的版本安装…")

    if not synced:
        if not base or not Path(base).exists():
            raise RuntimeError("没有可用的 Python，无法创建引擎环境")
        if not venv_python.is_file():
            _log(f"创建引擎环境：{venv_dir}")
            code, out = _run([base, "-m", "venv", str(venv_dir)], 300)
            if code != 0 or not venv_python.is_file():
                raise RuntimeError("创建引擎环境失败：" + _tail(out, 300))
        code, out = _run([str(venv_python), "-m", "pip", "--version"], 60)
        if code != 0:
            _run([str(venv_python), "-m", "ensurepip", "--upgrade"], 300)
        pins = _engine_pins(engine)
        if not pins:
            raise RuntimeError("引擎目录的 pyproject.toml 里读不到依赖版本")
        _progress(55, "pip 安装引擎锁定版本")
        _log("安装：" + "，".join(f"{k}=={v}" for k, v in sorted(pins.items())))
        code, out = _run([str(venv_python), "-m", "pip", "install",
                          "--disable-pip-version-check",
                          *[f"{k}=={v}" for k, v in sorted(pins.items())]], 1800)
        _log(_tail(out, 800))
        if code != 0:
            raise RuntimeError("pip 安装引擎依赖失败，请检查网络后重试")
    _progress(85, "校验依赖")
    code, out = _run([str(venv_python), "-c",
                      "import numpy, jinja2, yaml, regex, tqdm, PIL, pypdf, psutil"], 120)
    if code != 0:
        raise RuntimeError("引擎环境依赖仍不完整：" + _tail(out, 300))
    return str(venv_python)


def _fix_python(settings: dict) -> None:
    engine = cfg.resolve_engine_dir(settings)
    if (engine / "uv.lock").is_file() and (engine / "pyproject.toml").is_file():
        _progress(8, "检查引擎环境")
        _log(f"引擎使用 uv.lock，独立环境：{engine}")
        python = _fix_python_uv(engine, settings)
        merged = cfg.load()
        if str(merged.get("python") or "") != python:
            merged["python"] = python
            cfg.save(merged)
            _log("已把引擎的 .venv Python 写入设置")
        pyenv.invalidate()
        _progress(95, "依赖已齐全")
        _log("完成：依赖版本与 uv.lock 一致")
        return
    _progress(8, "查找 Python")
    _log("正在查找可用的 Python…")
    info = pyenv.resolve(force=True)
    if info.get("path") and info.get("deps_ok"):
        _progress(95, "依赖已齐全")
        _log(f"已就绪：{info.get('version')} · {info['path']}")
        if not str(settings.get("python") or "").strip():
            merged = cfg.load()
            merged["python"] = info["path"]
            cfg.save(merged)
            _log("已把该 Python 写入设置")
        return

    if not info.get("path"):
        if not _has_winget():
            raise RuntimeError("没找到可用的 Python，也没找到 winget；请手动安装 Python 3.12+")
        _progress(25, "安装 Python 3.12（winget）")
        _log("没有找到 Python，开始用 winget 安装 Python 3.12…")
        code, out = _winget_install("Python.Python.3.12", timeout=1800)
        _log(_tail(out, 800))
        if code != 0:
            raise RuntimeError("winget 安装 Python 失败，请手动安装 Python 3.12+")
        pyenv.invalidate()
        info = pyenv.resolve(force=True)
        if not info.get("path"):
            raise RuntimeError("Python 安装完成，但当前进程还看不到它；请重启启动器后再点一次")
        _log(f"已安装：{info.get('version')} · {info['path']}")

    python = info["path"]
    if not info.get("deps_ok"):
        _progress(55, "安装引擎依赖（pip）")
        _log(f"缺少依赖：{info.get('missing') or '未知'}，开始安装…")
        try:
            _pip_install(python, settings, allow_user=True)
        except RuntimeError as exc:
            _log(f"直接安装失败：{exc}")
            _progress(62, "创建独立 Python 环境（venv）")
            try:
                python = _make_venv(python)
            except RuntimeError as venv_exc:
                raise RuntimeError(f"{exc}；自动建独立环境也失败：{venv_exc}") from venv_exc
            _progress(72, "在独立环境中安装依赖")
            _pip_install(python, settings, allow_user=False)
        pyenv.invalidate()
        _progress(85, "校验依赖")
        info = pyenv.resolve(force=True)
        if not info.get("deps_ok"):
            # resolve 可能还没拿到新 venv，直接用它校验一次
            code, out = _run([python, "-c", "import numpy, jinja2, yaml, regex, tqdm, PIL, pypdf, psutil"],
                             120)
            if code != 0:
                raise RuntimeError(f"依赖仍未装齐：{_tail(out, 300)}")
            info = {"path": python, "deps_ok": True, "version": "venv"}

    merged = cfg.load()
    if str(merged.get("python") or "") != python:
        merged["python"] = python
        cfg.save(merged)
        _log("已把 Python 路径写入设置")
    _log("完成：Python 依赖已齐全")
