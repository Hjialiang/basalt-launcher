"""Basalt 启动器：环境检测（显卡、依赖、端口、模型文件、链路）。"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

from . import engine as eng
from . import models as mod
from . import settings as cfg

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _run(args: list[str], timeout: float = 20.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except FileNotFoundError:
        return 127, "命令不存在"
    except subprocess.TimeoutExpired:
        return 124, "超时"
    except OSError as exc:
        return 1, str(exc)


def memory_info() -> dict:
    """物理内存（不依赖 psutil）。"""
    total = available = 0
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total = stat.ullTotalPhys
            available = stat.ullAvailPhys
    return {"total": total, "available": available}


def gpu_list() -> list[dict]:
    code, out = _run([
        "nvidia-smi",
        "--query-gpu=index,name,memory.total,memory.used,compute_cap,driver_version,temperature.gpu,utilization.gpu",
        "--format=csv,noheader,nounits",
    ], timeout=8)
    gpus: list[dict] = []
    if code != 0:
        return gpus
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 8:
            continue
        try:
            gpus.append({
                "index": int(parts[0]),
                "name": parts[1],
                "vram_total_mib": int(float(parts[2])),
                "vram_used_mib": int(float(parts[3])),
                "compute": parts[4],
                "driver": parts[5],
                "temp_c": int(float(parts[6])),
                "util": int(float(parts[7])),
            })
        except ValueError:
            continue
    return gpus


def cpu_name() -> str:
    return platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER", "未知 CPU")


def avx512() -> bool | None:
    """从注册表/环境推断不了，改用引擎日志里的警告判断；这里返回 None 表示未知。"""
    return None


def cuda_info() -> dict:
    """CUDA 环境：驱动自带的 CUDA 版本、工具包版本、运行时 DLL。"""
    result = {"driver_cuda": "", "driver": "", "toolkit": "", "runtime_dll": False,
              "cublas": False, "cublas_dir": ""}
    code, out = _run(["nvidia-smi"], timeout=10)
    if code == 0:
        # 驱动版本行有两种写法：CUDA Version: 13.5 / CUDA UMD Version: 13.5
        match = re.search(r"CUDA[^:\n]{0,24}Version:\s*([\d.]+)", out)
        if match:
            result["driver_cuda"] = match.group(1)
        match = re.search(r"(?:KMD|Driver) Version:\s*([\d.]+)", out)
        if match:
            result["driver"] = match.group(1)
    code, out = _run(["nvcc", "--version"], timeout=15)
    if code == 0:
        match = re.search(r"release ([\d.]+)", out)
        if match:
            result["toolkit"] = match.group(1)
    dll = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvcuda.dll"
    result["runtime_dll"] = dll.exists()
    try:
        from . import fixers
        found = fixers.find_cublas_dir()
        result["cublas"] = bool(found)
        result["cublas_dir"] = str(found) if found else ""
    except Exception:      # noqa: BLE001
        result["cublas"] = False
        result["cublas_dir"] = ""
    return result


def _engine_pins(engine: Path) -> dict[str, str]:
    """引擎 pyproject.toml 里 [project] dependencies 的精确版本（x==y）。"""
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


def _python_versions(python: str, packages: list[str]) -> dict:
    script = (
        "import importlib.metadata as m, json\n"
        f"names = {packages!r}\n"
        "out = {}\n"
        "for n in names:\n"
        "    try: out[n] = m.version(n)\n"
        "    except Exception: out[n] = ''\n"
        "print(json.dumps(out))\n"
    )
    code, out = _run([python, "-c", script], timeout=30)
    if code != 0:
        return {}
    for line in reversed(out.strip().splitlines()):
        try:
            data = json.loads(line)
            if isinstance(data, dict):
                return data
        except Exception:      # noqa: BLE001
            continue
    return {}


def _item(key: str, title: str, status: str, detail: str, hint: str = "",
          action: dict | None = None) -> dict:
    item = {"key": key, "title": title, "status": status, "detail": detail, "hint": hint}
    if action:
        item["action"] = action
    return item


def scan_paths(settings: dict) -> list:
    """扫描路径：引擎目录、自动探测到的 Python、模型目录。"""
    rows = []
    engine_dir = Path(settings.get("engine_dir") or "")
    exe = engine_dir / "bin" / "basalt.exe"
    rows.append({
        "kind": "引擎目录",
        "path": str(engine_dir),
        "exists": engine_dir.exists(),
        "ok": exe.exists(),
        "detail": "bin\\basalt.exe 存在" if exe.exists() else (
            "目录存在，但缺 bin\\basalt.exe" if engine_dir.exists() else "目录不存在"),
    })

    from . import pyenv
    info = pyenv.resolve(force=True)
    if info.get("path"):
        detail = f"{info.get('version') or '?'} · 自动检测（{info.get('source') or '自动'}）"
        if not info.get("deps_ok"):
            detail += f" · 缺依赖：{info.get('missing', '未知')}"
        rows.append({"kind": "服务端 Python", "path": info["path"], "exists": True,
                     "ok": bool(info.get("deps_ok")), "detail": detail})
    else:
        rows.append({"kind": "服务端 Python", "path": "", "exists": False, "ok": False,
                     "detail": "没有找到可用的 Python（装一个 3.12+ 并安装依赖）"})

    for folder in settings.get("models_dirs", []):
        path = Path(folder)
        count = 0
        total = 0
        if path.exists():
            for item in path.rglob("*.basalt"):
                count += 1
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
        detail = (f"{count} 个 .basalt，共 {total / 2**30:.2f} GiB" if count
                  else ("目录存在，但没有 .basalt 文件" if path.exists() else "目录不存在"))
        rows.append({"kind": "模型目录", "path": str(path), "exists": path.exists(),
                     "ok": path.exists() and count > 0, "detail": detail})
    return rows


def _same_file(a: str, b: str) -> bool:
    """两个模型路径是否指向同一个文件（相对路径、大小写都不敏感）。"""
    if not a or not b:
        return False
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return a.strip().lower() == b.strip().lower()


def _engine_is_running(settings: dict) -> tuple[bool, str]:
    """引擎是否在运行（包括不是本启动器启动的外部进程），以及它加载的模型。

    只看 manager.running() 会漏掉「启动器重启过、引擎还在后台跑」的情况：
    那时 proc 为空，但端口上有服务、显存里已经装着模型。
    """
    try:
        state = eng.manager.status(settings)
    except Exception:      # noqa: BLE001
        return eng.manager.running(), eng.manager.model_path or ""
    running = bool(
        state.get("running")
        or state.get("external")
        or state.get("phase") in ("starting", "ready", "loaded", "external")
    )
    return running, state.get("model_path") or ""


def memory_verdict(
    model_size: int,
    vram_free: int,
    ram_free: int,
    *,
    running: bool,
    running_model: str,
    model_path: str,
    vram_used: int = 0,
    vram_total: int = 0,
) -> tuple[str, str, str]:
    """「显存 + 内存」这项检查的判定逻辑，抽出来方便单独测试。

    关键点：引擎已经在跑的时候，显存和内存本来就被它占着，不能再拿「空闲量」
    去和模型体积比，否则一定会判成放不下。
    """
    gib = 2 ** 30
    if not model_size:
        return ("info", f"显存空闲 {vram_free / gib:.1f} GiB · 内存可用 {ram_free / gib:.1f} GiB", "")
    size = model_size / gib
    if running:
        if not running_model or _same_file(running_model, model_path):
            detail = f"模型 {size:.1f} GiB，已经在运行，权重常驻显存与内存"
            if vram_total:
                detail += f"（显存 {vram_used / gib:.1f} / {vram_total / gib:.1f} GiB）"
            return ("ok", detail + "，空闲值偏低属正常", "")
        name = Path(running_model).name
        return ("warn",
                f"引擎正在运行另一个模型（{name}），当前模型 {size:.1f} GiB 需要先停引擎",
                "在「运行」页停止引擎，再启动这个模型")
    budget = vram_free + ram_free
    ratio = model_size / budget if budget else 9
    status = "ok" if ratio <= 0.92 else ("warn" if ratio <= 1.05 else "fail")
    detail = f"模型 {size:.1f} GiB，可用显存 {vram_free / gib:.1f} GiB + 内存 {ram_free / gib:.1f} GiB"
    hint = "" if status == "ok" else "内存紧张时先把其它占显存/内存的程序关掉，或调低常驻专家预算"
    return status, detail, hint


def detect(settings: dict, model_path: str = "") -> dict:
    items: list[dict] = []
    gpus = gpu_list()
    mem = memory_info()

    # 1 引擎（引擎目录可能指向仓库根，解析到实际版本）
    engine_path = cfg.resolve_engine_dir(settings)
    exe = cfg.engine_bin(settings)
    if exe.exists():
        code, out = _run([str(exe), "--version"], timeout=10)
        ver = out.strip().splitlines()[0] if out.strip() else "未知"
        items.append(_item("engine", "推理引擎", "ok" if code == 0 else "warn",
                           f"{exe.name} · {ver}" if code == 0 else f"存在但启动异常：{out.strip()[:120]}",
                           "" if code == 0 else "在「设置」里指向 basalt-v*-windows-x64 目录"))
    else:
        items.append(_item("engine", "推理引擎", "fail", f"找不到 {exe}",
                           "在「设置」里选择 Basalt 解压目录（含 bin\\basalt.exe）",
                           {"kind": "page", "page": "engines", "label": "去引擎管理安装"}))

    # 2 Python（服务端用，自动探测）
    from . import pyenv
    info = pyenv.resolve()
    engine_dir = cfg.resolve_engine_dir(settings)
    pins = _engine_pins(engine_dir)
    if info.get("path"):
        chosen = pyenv.effective(settings) or info["path"]
        detail = f"{Path(chosen).name} · {info.get('version', '?')} · 来源：{info.get('source') or '自动'}"
        mismatches = []
        if pins:
            installed = _python_versions(chosen, sorted(pins))
            for pkg, want in pins.items():
                got = installed.get(pkg, "")
                if not got:
                    mismatches.append(f"{pkg} 缺失")
                elif got != want:
                    mismatches.append(f"{pkg} {got} ≠ {want}")
        if mismatches:
            hint = ("在引擎目录运行 uv sync，或点一键修复"
                    if (engine_dir / "uv.lock").is_file() else "点一键修复重新安装引擎依赖")
            items.append(_item("python", "引擎依赖 · Python", "fail",
                               f"{detail} · 版本不一致：" + "，".join(mismatches[:4]),
                               hint,
                               {"kind": "fix", "target": "python", "label": "一键安装/修复"}))
        elif info.get("deps_ok"):
            items.append(_item("python", "引擎依赖 · Python", "ok",
                               detail + (" · 版本与 uv.lock 一致" if pins else "")))
        else:
            items.append(_item("python", "引擎依赖 · Python", "fail",
                               f"{detail} · 缺依赖：{info.get('missing', '未知')}",
                               f"用这个 Python 执行一次：{info['path']} -m pip install -r 引擎目录\\requirements.txt",
                               {"kind": "fix", "target": "python", "label": "一键安装/修复"}))
    else:
        items.append(_item("python", "引擎依赖 · Python", "fail",
                           "没有找到可用的 Python",
                           "安装 Python 3.12+ 并装好引擎目录下的 requirements.txt",
                           {"kind": "fix", "target": "python", "label": "一键安装/修复"}))

    # 3 显卡
    if gpus:
        g = gpus[0]
        cc = g["compute"]
        ok = cc.startswith("12.")
        items.append(_item(
            "gpu", "显卡", "ok" if ok else "warn",
            f"{g['name']} · 显存 {g['vram_total_mib']} MiB · 算力 {cc} · 驱动 {g['driver']} · {g['temp_c']}°C",
            "" if ok else "Basalt 需要 Blackwell（算力 12.0/12.1），其它架构无法运行",
        ))
    else:
        items.append(_item("gpu", "显卡", "fail", "nvidia-smi 不可用或没有 NVIDIA 显卡",
                           "Basalt 需要 NVIDIA Blackwell 显卡与较新的驱动"))

    # 3b CUDA 环境
    cuda = cuda_info()
    if cuda["driver_cuda"]:
        major = int(cuda["driver_cuda"].split(".")[0] or 0)
        detail = f"驱动附带 CUDA {cuda['driver_cuda']}（驱动 {cuda['driver'] or '?'}）"
        if cuda["toolkit"]:
            detail += f" · 工具包 nvcc {cuda['toolkit']}"
        else:
            detail += " · 没装 nvcc（引擎自带运行时，不影响）"
        detail += " · nvcuda.dll 存在" if cuda["runtime_dll"] else " · 缺 nvcuda.dll"
        if cuda.get("cublas"):
            detail += " · cuBLAS 已就绪"
            if major >= 13:
                items.append(_item("cuda", "CUDA 环境", "ok", detail))
            else:
                items.append(_item("cuda", "CUDA 环境", "warn", detail,
                                   "Basalt 需要 CUDA 13；升级 NVIDIA 驱动到 580+ 即可"))
        else:
            detail += " · 没找到 cublas64_13.dll（引擎会启动失败）"
            items.append(_item("cuda", "CUDA 环境", "warn" if major >= 13 else "fail", detail,
                               "点右侧按钮安装 CUDA 13 运行库，或把 cuBLAS 所在目录加入 PATH",
                               {"kind": "fix", "target": "cuda", "label": "一键安装/修复"}))
    else:
        items.append(_item("cuda", "CUDA 环境", "fail", "nvidia-smi 没有报告 CUDA 版本",
                           "先安装/升级 NVIDIA 驱动",
                           {"kind": "fix", "target": "cuda", "label": "一键安装/修复"}))

    # 4 内存 / 显存 与模型体积
    vram_total = sum(g["vram_total_mib"] for g in gpus) * 1024 * 1024
    vram_used = sum(g["vram_used_mib"] for g in gpus) * 1024 * 1024
    vram_free = max(vram_total - vram_used, 0)
    ram_free = mem["available"]
    model_size = 0
    if model_path and Path(model_path).exists():
        model_size = Path(model_path).stat().st_size
    running, running_model = _engine_is_running(settings)
    status, detail, hint = memory_verdict(
        model_size, vram_free, ram_free,
        running=running, running_model=running_model, model_path=model_path,
        vram_used=vram_used, vram_total=vram_total,
    )
    items.append(_item("memory", "显存 + 内存", status, detail, hint))

    # 5 模型文件
    if model_path:
        info = mod.file_info(Path(model_path))
        if info["valid"]:
            items.append(_item("model", "模型文件", "ok",
                               f"{Path(model_path).name} · {info['size'] / 2**30:.2f} GiB · 格式 v{info['version']}"))
        else:
            items.append(_item("model", "模型文件", "fail",
                               f"{Path(model_path).name}：{info['error']}",
                               "支持格式 v2 单文件与 v3 分卷；分卷请选择 -01.basalt 启动卷"))
    else:
        items.append(_item("model", "模型文件", "warn", "还没有选择模型", "到「模型管理」导入 .basalt 文件"))

    # 6 端口
    port = int(settings.get("port") or 8080)
    if eng.manager.running():
        items.append(_item("port", "服务端口", "ok", f"{port} 由本启动器启动的引擎占用"))
    elif eng.port_free(port):
        items.append(_item("port", "服务端口", "ok", f"{port} 空闲"))
    else:
        # 端口被占：先看是不是一个 Basalt（/health 不需要 Key，设置过 API Key 也能认）
        health = {}
        try:
            health = eng.http_json(f"http://127.0.0.1:{port}/health", "", timeout=1.5)
        except Exception:      # noqa: BLE001
            health = {}
        if str(health.get("service") or "").lower() == "basalt":
            name = health.get("model") or "未知模型"
            items.append(_item("port", "服务端口", "ok",
                               f"{port} 由外部启动的 Basalt 占用（{name}）",
                               "启动器会把它当成「外部引擎」显示，可直接连接使用"))
        else:
            items.append(_item("port", "服务端口", "fail", f"{port} 被别的程序占用",
                               "在「运行」里换一个端口"))

    # 7 开机自启
    try:
        from . import autostart as _autostart
        if _autostart.enabled():
            items.append(_item("autostart", "开机自启", "ok", "已登记到 HKCU\\...\\Run"))
        elif settings.get("autostart"):
            items.append(_item("autostart", "开机自启", "warn", "设置里开了，但注册表里没有",
                               "在「设置」里重新保存一次以写入自启项"))
        else:
            items.append(_item("autostart", "开机自启", "info", "未开启",
                               "在「设置 → 行为」里勾选「开机自启」"))
    except Exception as exc:      # noqa: BLE001
        items.append(_item("autostart", "开机自启", "info", f"读取失败：{exc}"))

    # 8 局域网访问（Web 界面）
    try:
        from . import net as _net
        ui_port = int(settings.get("ui_port") or 8799)
        if settings.get("web_lan"):
            allowed, why = _net.port_allowed(ui_port)
            urls = "、".join(_net.lan_urls(ui_port, str(settings.get("web_token") or "")))
            items.append(_item("weblan", "局域网界面", "ok" if allowed else "warn",
                               f"已开启 · {urls} · {why}",
                               "" if allowed else "以管理员身份运行一次 allow-firewall.ps1"))
        else:
            items.append(_item("weblan", "局域网界面", "info", "未开启（仅本机可访问）",
                               "在「设置 → 局域网访问（Web 界面）」里开启"))
    except Exception as exc:      # noqa: BLE001
        items.append(_item("weblan", "局域网界面", "info", f"读取失败：{exc}"))

    # 9 链路
    if eng.manager.running():
        try:
            data = eng.http_json(f"{eng.manager.base_url()}/v1/models", eng.manager.api_key, timeout=2.0)
            names = ", ".join(m.get("id", "") for m in data.get("data", []))
            items.append(_item("link", "接口连通", "ok", f"/v1/models 正常：{names}"))
        except Exception as exc:      # noqa: BLE001
            items.append(_item("link", "接口连通", "warn", f"调用失败：{exc}"))
    else:
        items.append(_item("link", "接口连通", "info", "引擎没在运行，启动后再测"))

    summary = {
        "ok": sum(1 for i in items if i["status"] == "ok"),
        "warn": sum(1 for i in items if i["status"] == "warn"),
        "fail": sum(1 for i in items if i["status"] == "fail"),
    }
    return {
        "items": items,
        "summary": summary,
        "machine": {
            "cpu": cpu_name(),
            "cores": os.cpu_count(),
            "ram_total": mem["total"],
            "ram_available": mem["available"],
            "gpus": gpus,
            "platform": f"{platform.system()} {platform.release()} · Python {platform.python_version()}",
        },
    }
