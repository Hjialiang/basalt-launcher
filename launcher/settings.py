"""Basalt 启动器 —— 设置与路径。"""
from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

# 打包成 exe（PyInstaller）后：代码在临时解包目录，数据要落在 exe 旁边
FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    APP_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = APP_DIR

DATA_DIR = APP_DIR / "data"
WEB_DIR = BUNDLE_DIR / "web"
LOG_DIR = DATA_DIR / "logs"
RUN_DIR = DATA_DIR / "runs"

DEFAULTS = {
    "engine_dir": "",
    "engine_root": "",
    "engine_auto_check": True,
    "engine_check_hours": 6,
    "engine_include_prerelease": False,
    "engine_mirror": "",
    "python": "",
    "models_dirs": [],
    "host": "127.0.0.1",
    "port": 8080,
    "lan": False,
    "api_key": "",
    "kv": "int8",
    "kv_resident": 0,
    "max_context": 131072,
    "max_running": 1,
    "vision": "dynamic",
    "ple_io": "direct",
    "gpu": "0",
    "resident_budget_gib": 0,
    "vram_reserve_mib": 512,
    "ram_reserve_mib": 1024,
    "checkpoint_pool_mib": 2048,
    "expert_cache": "",
    "spec": 8,
    "extra_args": "",
    "last_model": "",
    "auth_user": "admin",
    "auth_pass": "",
    "session_hours": 24,
    "login_max_fails": 5,
    "login_lock_minutes": 30,
    "theme": "auto",
    "locale": "auto",
    "ui_port": 8799,
    "web_lan": False,
    "web_token": "",
    "stop_engine_on_exit": True,
    "watchdog_seconds": 45,
    "autostart": False,
    "autostart_hidden": True,
    "auto_model": "",
    "model_source": "huggingface",
    "modelscope_token": "",
}

SETTINGS_FILE = DATA_DIR / "settings.json"
MODELS_FILE = DATA_DIR / "models.json"


def ensure_dirs() -> None:
    for d in (DATA_DIR, LOG_DIR, RUN_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _read_json(path: Path, fallback):
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except Exception:
        return copy.deepcopy(fallback)


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)




def _version_key(name: str) -> tuple:
    """basalt-v0.7.10 要排在 v0.7.9 前面，不能纯按字符串比。"""
    nums = re.findall(r"\d+", name)
    return tuple(int(n) for n in nums)


def _auto_engine_dir(extra_roots: list[Path] | None = None) -> str:
    """没填引擎目录时，找几个常见位置：自定义仓库、工作区 engines、启动器里面、启动器旁边。"""
    candidates = list(extra_roots or []) + [
        APP_DIR / "engines", APP_DIR / "engine", APP_DIR / "basalt",
        APP_DIR.parent / "engines", APP_DIR.parent,
    ]
    for base in candidates:
        if not base.is_dir():
            continue
        if (base / "bin" / "basalt.exe").is_file():
            return str(base)
        children = [c for c in base.glob("basalt*")
                    if (c / "bin" / "basalt.exe").is_file()]
        if children:
            children.sort(key=lambda c: _version_key(c.name), reverse=True)
            return str(children[0])
    return ""


def _auto_model_dirs() -> list[str]:
    """没配模型目录时，猜几个：启动器旁的 basalt_model / models、启动器里的 models。"""
    out = []
    for candidate in (APP_DIR / "models", APP_DIR.parent / "basalt_model",
                      APP_DIR.parent / "models", APP_DIR.parent / "image"):
        if candidate.is_dir():
            out.append(str(candidate))
    return out


def load() -> dict:
    ensure_dirs()
    data = _read_json(SETTINGS_FILE, {})
    merged = copy.deepcopy(DEFAULTS)
    if isinstance(data, dict):
        for k, v in data.items():
            if k in merged:
                merged[k] = v
    if not isinstance(merged.get("models_dirs"), list) or not merged["models_dirs"]:
        merged["models_dirs"] = _auto_model_dirs()
    stored_engine = str(merged.get("engine_dir") or "").strip()
    current_engine = stored_engine
    try:
        engine_ok = bool(current_engine) and Path(current_engine).expanduser().is_dir()
    except OSError:
        engine_ok = False
    custom_root = str(merged.get("engine_root") or "").strip()
    extra = []
    if custom_root:
        root_path = Path(custom_root).expanduser()
        if not root_path.is_absolute():
            root_path = APP_DIR / root_path
        extra = [root_path]
    if not engine_ok:
        # 空着，或者指向一个已经不存在的路径（换了机器/删了目录）时重新探测
        detected = _auto_engine_dir(extra)
        merged["engine_dir"] = detected
        if detected and stored_engine != detected:
            # 探测结果写回文件，下次启动、自检、运行页看到的是同一个路径
            try:
                _write_json(SETTINGS_FILE, merged)
            except OSError:
                pass
    # 旧版本可能把默认仓库写成了绝对路径；清回空值，让它跟着启动器位置走
    stored_root = str(merged.get("engine_root") or "").strip()
    if stored_root:
        try:
            if Path(stored_root).expanduser().resolve() == (APP_DIR / "engines").resolve():
                merged["engine_root"] = ""
        except OSError:
            pass
    return merged


def save(settings: dict) -> dict:
    merged = copy.deepcopy(DEFAULTS)
    merged.update({k: v for k, v in settings.items() if k in merged})
    _write_json(SETTINGS_FILE, merged)
    return merged


def engine_bin(settings: dict) -> Path:
    return Path(settings["engine_dir"]) / "bin" / "basalt.exe"


def engine_ready(settings: dict) -> tuple[bool, str]:
    exe = engine_bin(settings)
    if not exe.exists():
        return False, f"找不到引擎：{exe}"
    from . import pyenv
    python = pyenv.effective(settings)
    if not python or not Path(python).exists():
        return False, "找不到可用的服务端 Python（自检里看「服务端 Python」一项）"
    return True, ""


def models_registry() -> list:
    data = _read_json(MODELS_FILE, [])
    return data if isinstance(data, list) else []


def save_models(entries: list) -> None:
    _write_json(MODELS_FILE, entries)


def local_ipv4() -> list[str]:
    """本机局域网 IPv4（用于显示 LAN 地址）。"""
    import socket

    out: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in out and not ip.startswith("127."):
                out.append(ip)
    except Exception:
        pass
    if not out:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            out.append(s.getsockname()[0])
            s.close()
        except Exception:
            pass
    return out
