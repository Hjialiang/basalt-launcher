"""Basalt 启动器：硬件与引擎遥测（CPU / 内存 / 磁盘 / GPU / 引擎指标）。"""
from __future__ import annotations

from pathlib import Path

import json
import shutil
import subprocess
import threading
import time

try:
    import psutil
except Exception:      # noqa: BLE001 - 没有 psutil 时退回 ctypes
    psutil = None

CREATE_NO_WINDOW = 0x08000000

_lock = threading.Lock()
_state: dict = {
    "cpu_at": 0.0,
    "disk_at": 0.0,
    "disk_io": None,
    "cpu_pct": 0.0,
    "cpu_freq": 0.0,
    "mem_modules": None,
    "mem_modules_at": 0.0,
    "net_at": 0.0,
    "net_io": None,
}


def _run(args: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, encoding="mbcs",
                              errors="replace", timeout=timeout, creationflags=CREATE_NO_WINDOW)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:      # noqa: BLE001
        return 1, str(exc)


# ---------- CPU ----------
def _cpu() -> dict:
    cores = psutil.cpu_count(logical=False) if psutil else None
    threads = psutil.cpu_count(logical=True) if psutil else None
    usage = 0.0
    freq = 0.0
    if psutil:
        if _state["cpu_at"] == 0.0:
            usage = float(psutil.cpu_percent(interval=0.12))     # 首次要有个采样窗口
            _state["cpu_at"] = time.time()
        else:
            usage = float(psutil.cpu_percent(interval=None))
        try:
            f = psutil.cpu_freq()
            freq = float(f.current) if f else 0.0
        except Exception:      # noqa: BLE001
            freq = 0.0
    import os
    return {
        "name": os.environ.get("PROCESSOR_IDENTIFIER", "CPU"),
        "cores": cores or (os.cpu_count() or 0),
        "threads": threads or (os.cpu_count() or 0),
        "usage": round(usage, 1),
        "freq_mhz": round(freq),
    }


# ---------- 内存 ----------
def _memory_modules() -> list:
    """内存条信息（WMI，缓存 5 分钟，放后台线程避免卡住轮询）。"""
    now = time.time()
    if _state["mem_modules"] is not None and now - _state["mem_modules_at"] < 300:
        return _state["mem_modules"]
    if _state["mem_modules"] is None and now - _state["mem_modules_at"] < 30:
        return []          # 后台还在查

    def worker():
        script = ("Get-CimInstance Win32_PhysicalMemory | "
                  "Select-Object Capacity,Speed,ConfiguredClockSpeed,Manufacturer,PartNumber | "
                  "ConvertTo-Json -Compress")
        code, out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=20)
        modules = []
        if code == 0 and out.strip():
            try:
                data = json.loads(out.strip())
                if isinstance(data, dict):
                    data = [data]
                for item in data:
                    modules.append({
                        "size_gib": round((item.get("Capacity") or 0) / 1024 ** 3, 0),
                        "speed": item.get("ConfiguredClockSpeed") or item.get("Speed") or 0,
                        "rated": item.get("Speed") or 0,
                        "manufacturer": (item.get("Manufacturer") or "").strip(),
                    })
            except Exception:      # noqa: BLE001
                modules = []
        with _lock:
            _state["mem_modules"] = modules
            _state["mem_modules_at"] = time.time()

    _state["mem_modules_at"] = now
    threading.Thread(target=worker, daemon=True).start()
    return []


def _memory() -> dict:
    total = used = available = 0
    if psutil:
        vm = psutil.virtual_memory()
        total, used, available = vm.total, vm.total - vm.available, vm.available
    else:
        import ctypes

        class MEMSTATUS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        stat = MEMSTATUS()
        stat.dwLength = ctypes.sizeof(MEMSTATUS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
        total, available = stat.ullTotalPhys, stat.ullAvailPhys
        used = total - available
    return {
        "total": total,
        "used": used,
        "available": available,
        "percent": round((used / total) * 100, 1) if total else 0,
        "modules": _memory_modules(),
    }


# ---------- 磁盘 ----------
def _disk() -> dict:
    drive = (Path(__file__).resolve().parent.parent.drive or "C:") + "\\"
    total, used, free = shutil.disk_usage(drive)
    read_mb = write_mb = 0.0
    if psutil:
        try:
            io = psutil.disk_io_counters()
            now = time.time()
            with _lock:
                prev = _state["disk_io"]
                prev_at = _state["disk_at"]
                _state["disk_io"] = (io.read_bytes, io.write_bytes)
                _state["disk_at"] = now
            if prev and now - prev_at > 0.2:
                dt = now - prev_at
                read_mb = (io.read_bytes - prev[0]) / dt / 1024 ** 2
                write_mb = (io.write_bytes - prev[1]) / dt / 1024 ** 2
        except Exception:      # noqa: BLE001
            pass
    return {
        "drive": "C:",
        "total": total,
        "used": used,
        "free": free,
        "percent": round((used / total) * 100, 1) if total else 0,
        "read_mbps": round(max(read_mb, 0.0), 1),
        "write_mbps": round(max(write_mb, 0.0), 1),
    }


# ---------- GPU ----------
def _gpu() -> list:
    code, out = _run([
        "nvidia-smi",
        "--query-gpu=index,name,memory.total,memory.used,utilization.gpu,temperature.gpu,"
        "power.draw,power.limit,clocks.sm,fan.speed",
        "--format=csv,noheader,nounits",
    ], timeout=6)
    gpus = []
    if code != 0:
        return gpus
    for line in out.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 10:
            continue
        def num(i, cast=float):
            try:
                return cast(float(parts[i]))
            except (ValueError, IndexError):
                return 0
        gpus.append({
            "index": num(0, int),
            "name": parts[1],
            "vram_total_mib": num(2, int),
            "vram_used_mib": num(3, int),
            "util": num(4, int),
            "temp_c": num(5, int),
            "power_w": num(6),
            "power_limit_w": num(7),
            "clock_mhz": num(8, int),
            "fan_pct": num(9, int),
        })
    return gpus


# ---------- 网络 ----------
def _network() -> dict:
    """网卡吞吐（累计值与实时速率，psutil 不在时返回 0）。"""
    down = up = 0.0
    total_down = total_up = 0
    if psutil:
        try:
            io = psutil.net_io_counters()
            now = time.time()
            with _lock:
                prev = _state["net_io"]
                prev_at = _state["net_at"]
                _state["net_io"] = (io.bytes_recv, io.bytes_sent)
                _state["net_at"] = now
            total_down, total_up = io.bytes_recv, io.bytes_sent
            if prev and now - prev_at > 0.2:
                dt = now - prev_at
                down = max((io.bytes_recv - prev[0]) / dt / 1024 ** 2, 0.0)
                up = max((io.bytes_sent - prev[1]) / dt / 1024 ** 2, 0.0)
        except Exception:      # noqa: BLE001
            pass
    return {
        "down_mbps": round(down, 2),
        "up_mbps": round(up, 2),
        "total_down": total_down,
        "total_up": total_up,
        "available": bool(psutil),
    }


def snapshot() -> dict:
    """一次硬件快照（前端每 2 秒拉一次）。"""
    return {
        "at": time.time(),
        "cpu": _cpu(),
        "memory": _memory(),
        "disk": _disk(),
        "net": _network(),
        "gpus": _gpu(),
        "psutil": bool(psutil),
    }


# ---------- 引擎指标 ----------
def _parse_prometheus(text: str) -> dict:
    """把 /metrics 的文本指标收成 {name: sum}；直方图的 bucket 不收。"""
    out: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        head, _sep, value = line.rpartition(" ")
        if not head:
            continue
        name = head.split("{", 1)[0]
        if name.endswith("_bucket"):
            continue
        try:
            out[name] = out.get(name, 0.0) + float(value)
        except ValueError:
            continue
    return out


def engine_metrics(base_url: str, key: str = "") -> dict:
    """引擎自带的监测数据：/v1/status + /metrics。

    0.7.1 的 /metrics 返回的是 JSON（老版本是 Prometheus 文本），两种都认。
    JSON 形态里还带 experts_map（每个专家住在哪一层），监测页的专家图用它。
    """
    import json as _json
    import urllib.request

    from .engine import http_json

    result: dict = {"ok": False}
    try:
        status = http_json(f"{base_url}/v1/status", key, timeout=3)
    except Exception:      # noqa: BLE001
        return result
    result["ok"] = True
    result["status"] = status

    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
        headers["x-api-key"] = key
    raw_text = ""
    try:
        req = urllib.request.Request(f"{base_url}/metrics", headers=headers)
        with urllib.request.urlopen(req, timeout=4) as resp:
            raw_text = resp.read().decode("utf-8", "replace")
    except Exception:      # noqa: BLE001
        raw_text = ""

    data: dict = {}
    if raw_text.lstrip().startswith("{"):
        try:
            data = _json.loads(raw_text)
        except Exception:      # noqa: BLE001
            data = {}

    if data:
        live = data.get("live") or {}
        totals = data.get("totals") or {}
        engine = data.get("engine") or {}
        slots = live.get("slots") or {}
        reqs = data.get("requests") or []
        last = reqs[0] if reqs else {}
        prompt_tokens = last.get("prompt_tokens") or 0
        prompt_ms = last.get("prompt_ms") or 0
        prefill_tps = (prompt_tokens / (prompt_ms / 1000)) if prompt_ms else (live.get("prefill_tok_s_mean") or 0)
        result["raw"] = data
        result["experts_map"] = data.get("experts_map") or {}
        result["metrics"] = {
            "decode_tps": round(float(live.get("tok_s") or last.get("decode_tok_s") or 0), 1),
            "prefill_tps": round(float(prefill_tps or 0), 1),
            "running": int(slots.get("active") or 0),
            "waiting": int(slots.get("queue_depth") or live.get("queued") or 0),
            "requests_total": int(totals.get("requests") or 0),
            "gen_tokens_total": int(totals.get("written") or 0),
            "draft_ok": int(last.get("drafts_accepted") or 0),
            "draft_total": int(last.get("drafts_offered") or 0),
            "prefix_hit": round(float(last.get("hit_rate") or 0) * 100, 1),
            "expert_slots": engine.get("expert_slots"),
            "expert_total": engine.get("expert_total"),
            "max_context": engine.get("max_context"),
            "ttft_s": last.get("ttft_s"),
            "state": live.get("state") or "",
        }
        return result

    metrics = _parse_prometheus(raw_text)

    def g(name: str) -> float:
        return float(metrics.get(f"basalt_{name}", 0.0))

    requests = g("request_duration_seconds_count")
    latency_sum = g("request_duration_seconds_sum")
    draft_total, draft_ok = g("draft_tokens_total"), g("draft_tokens_accepted_total")
    prefix_q, prefix_hit = g("prefix_cache_query_tokens_total"), g("prefix_cache_hit_tokens_total")
    last = (status.get("last_timings") or {})
    # 空闲时 gauge 归零，用“最近一次请求”的数字兜底，面板才不会全是 0
    decode_tps = g("decode_tokens_per_second") or float(last.get("predicted_per_second") or 0)
    prefill_tps = g("prefill_tokens_per_second") or float(last.get("prompt_per_second") or 0)
    result["metrics"] = {
        "decode_tps": round(decode_tps, 1),
        "prefill_tps": round(prefill_tps, 1),
        "idle": g("requests_running") < 1,
        "running": int(g("requests_running")),
        "waiting": int(g("requests_waiting")),
        "requests_total": int(requests),
        "avg_latency_s": round(latency_sum / requests, 2) if requests else 0,
        "draft_total": int(draft_total),
        "draft_ok": int(draft_ok),
        "prefix_hit": round(100.0 * prefix_hit / prefix_q, 1) if prefix_q else 0,
        "gen_tokens_total": int(g("generated_tokens_total")),
        "expert_slots": int(g("expert_slots")) or None,
        "max_context": status.get("max_context") or (status.get("model") or {}).get("n_ctx"),
        "state": "",
    }
    return result
