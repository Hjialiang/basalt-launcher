"""Basalt 启动器：引擎进程管理、配置生成、日志、状态查询。"""
from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path

from . import settings as cfg
from . import pyenv

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def http_json(url: str, key: str = "", timeout: float = 2.0, payload=None, timeout_post: float = 120.0):
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = f"Bearer {key}"
        headers["x-api-key"] = key
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout if payload is None else timeout_post) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _pid_on_port(port: int) -> int:
    """谁在监听这个端口（Windows: netstat -ano）。"""
    try:
        proc = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                              encoding="mbcs", errors="replace", timeout=10,
                              creationflags=CREATE_NO_WINDOW)
    except Exception:      # noqa: BLE001
        return 0
    for line in (proc.stdout or "").splitlines():
        text = line.strip()
        if f":{port} " not in text or "LISTENING" not in text.upper():
            continue
        parts = text.split()
        try:
            return int(parts[-1])
        except (ValueError, IndexError):
            continue
    return 0


class EngineManager:
    """一个 Basalt 引擎进程的一生。"""
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.phase = "idle"          # idle|starting|ready|loaded|error|stopping|external
        self.model_path = ""
        self.model_name = ""
        self.port = 8080
        self.host = "127.0.0.1"
        self.api_key = ""
        self.started_at = 0.0
        self.error = ""
        self.log: deque = deque(maxlen=6000)
        self._seq = 0
        self._log_file: Path | None = None
        self._reader: threading.Thread | None = None
        self._samples: deque = deque(maxlen=120)      # (t, decode_tok_s)
        self._external_checked = 0.0
        self._external_info: dict | None = None

    # ---------- 日志 ----------
    def _append(self, text: str, kind: str = "out") -> None:
        with self.lock:
            self._seq += 1
            self.log.append({"n": self._seq, "t": time.time(), "text": text, "kind": kind})
        if self._log_file:
            try:
                fresh = not self._log_file.exists()
                with self._log_file.open("a", encoding="utf-8") as fh:
                    if fresh:
                        fh.write("\ufeff")
                    fh.write(text + "\n")
            except OSError:
                pass

    def logs(self, after: int = 0) -> dict:
        with self.lock:
            lines = [line for line in self.log if line["n"] > after]
            return {"lines": lines, "next": self._seq}

    # ---------- 配置 ----------
    def build_config(self, settings: dict, model_path: str) -> Path:
        lan = bool(settings.get("lan"))
        host = "0.0.0.0" if lan else "127.0.0.1"
        gpu = str(settings.get("gpu") or "0").strip() or "0"
        entry = {
            "model": model_path,
            "alias": Path(model_path).stem,
            "gpu": gpu,
            "max-context": int(settings.get("max_context") or 8192),
            "max-running": int(settings.get("max_running") or 1),
            "fit-max-tokens": True,      # 长对话贴近上下文上限时自动收缩 max_tokens，而不是直接 400
        }
        # gpu-mode 是模型条目里的选项；gpu 写了多张卡时 Basalt 要求显式给出（单卡不能带）
        gpu_parts = [part.strip() for part in gpu.split(",") if part.strip()]
        multi_gpu = gpu.lower() == "all" or len(gpu_parts) > 1
        gpu_mode = str(settings.get("gpu_mode") or "").strip().lower()
        if multi_gpu:
            if gpu_mode not in ("peer", "split", "pool"):
                gpu_mode = "peer"
            entry["gpu-mode"] = gpu_mode
        kv = settings.get("kv") or "fp16"
        if kv:
            entry["kv"] = kv
        vision = settings.get("vision") or "off"
        if vision != "off":
            entry["vision"] = vision

        engine: dict = {"ple-io": settings.get("ple_io") or "direct", "resident-experts": True}
        if int(settings.get("resident_budget_gib") or 0) > 0:
            engine["resident-budget-gib"] = int(settings["resident_budget_gib"])
        if int(settings.get("kv_resident") or 0) > 0:
            engine["kv-resident"] = int(settings["kv_resident"])
        if int(settings.get("vram_reserve_mib") or 0) > 0:
            engine["vram-reserve-mib"] = int(settings["vram_reserve_mib"])
        if int(settings.get("ram_reserve_mib") or 0) > 0:
            engine["ram-reserve-mib"] = int(settings["ram_reserve_mib"])
        if int(settings.get("checkpoint_pool_mib") or 0) > 0:
            engine["checkpoint-pool-mib"] = int(settings["checkpoint_pool_mib"])
        if multi_gpu and gpu_mode == "peer":
            try:
                peer_reserve = max(0, int(settings.get("peer_reserve_mib") or 0))
            except (TypeError, ValueError):
                peer_reserve = 0
            if peer_reserve > 0:
                engine["peer-reserve-mib"] = peer_reserve
        if "spec" in settings and settings["spec"] not in (None, ""):
            engine["spec"] = int(settings["spec"])
        cache = settings.get("expert_cache")
        if cache not in (None, "", "auto"):
            try:
                engine["expert-cache"] = int(cache)
            except (TypeError, ValueError):
                pass
        elif cache == "auto":
            engine["expert-cache"] = "auto"

        server: dict = {"host": host, "port": int(settings.get("port") or 8080)}
        if lan:
            server["allowed-host"] = ["*"]

        payload = {"version": 2, "models": [entry], "engine": engine, "server": server}
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in Path(model_path).stem)[:40]
        path = cfg.RUN_DIR / f"{safe or 'model'}.config.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def command(self, settings: dict, config_path: Path) -> list[str]:
        exe = cfg.engine_bin(settings)
        python = pyenv.effective(settings)
        args = [str(exe), "serve", "--config", str(config_path), "--python", str(python)]
        extra = (settings.get("extra_args") or "").strip()
        if extra:
            try:
                args += shlex.split(extra, posix=False)
            except ValueError:
                args += extra.split()
        if settings.get("lan") and settings.get("api_key"):
            args += ["--api-key", str(settings["api_key"])]
        return args

    # ---------- 生命周期 ----------
    def start(self, settings: dict, model_path: str) -> tuple[bool, str]:
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return False, "引擎已经在运行"
            if self.proc:
                self.proc = None

        ok, why = cfg.engine_ready(settings)
        if not ok:
            return False, why
        model = Path(model_path)
        if not model.exists():
            return False, f"模型文件不存在：{model}"

        port = int(settings.get("port") or 8080)
        if not port_free(port):
            return False, f"端口 {port} 已被占用（可能有另一个 Basalt 或别的程序）"

        config_path = self.build_config(settings, str(model))
        args = self.command(settings, config_path)

        cfg.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._log_file = cfg.LOG_DIR / f"serve-{time.strftime('%Y%m%d-%H%M%S')}.log"
        with self.lock:
            self.phase = "starting"
            self.error = ""
            self.model_path = str(model)
            self.model_name = model.stem
            self.port = port
            self.host = "0.0.0.0" if settings.get("lan") else "127.0.0.1"
            self.api_key = str(settings.get("api_key") or "")
            self.started_at = time.time()
            self.log.clear()
            self._seq = 0
            self._samples.clear()

        self._append("$ " + " ".join(f'"{a}"' if " " in a else a for a in args), "cmd")
        try:
            creation = CREATE_NO_WINDOW
            self.proc = subprocess.Popen(
                args,
                cwd=str(cfg.resolve_engine_dir(settings)),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation,
            )
        except OSError as exc:
            with self.lock:
                self.phase = "error"
                self.error = f"启动失败：{exc}"
            return False, self.error

        self._reader = threading.Thread(target=self._read_loop, name="basalt-log", daemon=True)
        self._reader.start()
        self._external_info = None
        return True, "已启动，正在加载"

    def _read_loop(self) -> None:
        proc = self.proc
        if not proc or not proc.stdout:
            return
        for raw in proc.stdout:
            for line in raw.replace("\r", "\n").split("\n"):
                line = line.rstrip()
                if not line:
                    continue
                self._ingest(line)
        code = proc.wait()
        with self.lock:
            if self.proc is proc:
                self.proc = None
                if self.phase not in ("error", "idle"):
                    self.phase = "error" if code else "idle"
                if code:
                    self.error = f"引擎退出，代码 {code}"
        self._append(f"[退出] 引擎进程结束，代码 {code}", "err" if code else "info")

    def _ingest(self, line: str) -> None:
        kind = "out"
        low = line.lower()
        if "[server] error" in low or "fatal" in low or "traceback" in low:
            kind = "err"
        elif "[server] warning" in low:
            kind = "warn"
        elif "loaded" in low or "ready" in low:
            kind = "ok"
        self._append(line, kind)

        with self.lock:
            if "[server] ready" in low:
                if self.phase in ("starting", "idle"):
                    self.phase = "ready"
            if "weights" in low and "loaded" in low:
                self.phase = "loaded"
            if "[server] error" in low:
                self.phase = "error"
                self.error = line.split("error:", 1)[-1].strip()
            if "[server] stopped" in low:
                if self.phase not in ("error",):
                    self.phase = "idle"
            # 采样: "live | s1 tg=50/400 76.4t/s"
            if "t/s" in low and "live" in low:
                try:
                    token = line.split()[-1]
                    self._samples.append((time.time(), float(token.rstrip("t/s"))))
                except (ValueError, IndexError):
                    pass

    def stop(self, settings: dict | None = None, wait: float = 20.0) -> tuple[bool, str]:
        with self.lock:
            proc = self.proc
        if not proc or proc.poll() is not None:
            # 不是我们启的，但端口上还有服务：按端口找 PID 结束掉
            ext = self._external_info or self._probe_external(settings or cfg.load())
            if ext:
                return self._stop_external(ext)
            self.proc = None
            self.phase = "idle"
            return False, "引擎没在运行"
        with self.lock:
            self.phase = "stopping"
            pid = proc.pid
        self._append(f"[停止] 结束进程树 pid={pid}", "info")
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=15)
        except Exception as exc:      # noqa: BLE001
            return False, f"结束进程失败：{exc}"
        deadline = time.time() + wait
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        with self.lock:
            if proc.poll() is None:
                return False, "进程没有退出"
            self.proc = None
            self.phase = "idle"
        return True, "已停止"

    # ---------- 状态 ----------
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def running(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def status(self, settings: dict) -> dict:
        """引擎 + 机器状态：优先问 /v1/status，拿不到就退回日志与进程信息。"""
        info: dict = {
            "phase": self.phase,
            "running": self.running(),
            "pid": self.proc.pid if self.proc else None,
            "model": self.model_name,
            "model_path": self.model_path,
            "port": self.port,
            "host": self.host,
            "lan": bool(settings.get("lan")),
            "started_at": self.started_at,
            "uptime": (time.time() - self.started_at) if self.started_at and self.running() else 0,
            "error": self.error,
            "api_key": self.api_key,
            "log_file": str(self._log_file) if self._log_file else "",
            "external": False,
        }
        live = None
        if self.running():
            try:
                live = http_json(f"{self.base_url()}/v1/status", self.api_key, timeout=2.0)
            except Exception:
                live = None
        else:
            # 不是我们启动的，但端口上有服务 -> 外部进程
            ext = self._probe_external(settings)
            if ext:
                info.update(ext)
        if live:
            machine = live.get("machine") or {}
            timings = live.get("last_timings") or {}
            gpu = machine.get("gpu") or {}
            ram = machine.get("ram") or {}
            info["live"] = {
                "loaded": live.get("loaded"),
                "model": live.get("model"),
                "uptime_s": live.get("uptime_s"),
                "gpu": gpu,
                "ram": ram,
                "context": live.get("context") or {},
                "concurrency": live.get("concurrency") or {},
                "vision": live.get("vision") or {},
                "last": {
                    "decode_tps": timings.get("predicted_per_second", 0),
                    "prompt_tps": timings.get("prompt_per_second", 0),
                    "ttft_ms": (timings.get("prompt_ms") or 0),
                    "drafts": timings.get("draft_n", 0),
                    "drafts_ok": timings.get("draft_n_accepted", 0),
                    "at": timings.get("at", 0),
                },
                "dialects": live.get("dialects") or [],
            }
            if not self.running():
                info["phase"] = "external"
        info["samples"] = [{"t": t, "v": v} for t, v in self._samples]
        if settings.get("lan"):
            info["lan_urls"] = [f"http://{ip}:{self.port}/v1" for ip in cfg.local_ipv4()]
        return info

    def _stop_external(self, ext: dict) -> tuple[bool, str]:
        port = int(ext.get("port") or 8080)
        pid = _pid_on_port(port)
        if not pid:
            self._external_info = None
            self._external_checked = 0.0
            self.phase = "idle"
            return False, f"找不到占用 {port} 端口的进程"
        self._append(f"[停止] 结束外部引擎 pid={pid}（端口 {port}）", "info")
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=15)
        except Exception as exc:      # noqa: BLE001
            return False, f"结束进程失败：{exc}"
        deadline = time.time() + 20
        while time.time() < deadline:
            if port_free(port):
                self._external_info = None
                self._external_checked = 0.0
                self.phase = "idle"
                return True, "已停止（外部启动的引擎）"
            time.sleep(0.3)
        return False, "外部引擎没有在 20 秒内退出"

    def _probe_external(self, settings: dict) -> dict | None:
        now = time.time()
        if now - self._external_checked < 3:
            return self._external_info
        self._external_checked = now
        port = int(settings.get("port") or 8080)
        key = str(settings.get("api_key") or "")
        try:
            payload = http_json(f"http://127.0.0.1:{port}/v1/models", key, timeout=1.5)
            names = [m.get("id") for m in payload.get("data", [])]
            self._external_info = {
                "external": True,
                "phase": "external",
                "port": port,
                "model": ", ".join(n for n in names if n) or "未知模型",
                "model_path": "",
                "api_key": key,
                "running": True,
            }
        except Exception:
            self._external_info = None
        return self._external_info

    def test_request(self, settings: dict, prompt: str = "只回复两个字：正常", max_tokens: int = 24) -> dict:
        if not self.running():
            return {"ok": False, "error": "引擎没在运行"}
        t0 = time.time()
        try:
            data = http_json(
                f"{self.base_url()}/v1/chat/completions", self.api_key, timeout_post=180,
                payload={"model": self.model_name or "model",
                         "messages": [{"role": "user", "content": prompt}],
                         "max_tokens": max_tokens, "temperature": 0.2,
                         "reasoning_effort": "off"},
            )
        except Exception as exc:      # noqa: BLE001
            return {"ok": False, "error": str(exc), "seconds": time.time() - t0}
        dt = time.time() - t0
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        return {
            "ok": True,
            "seconds": round(dt, 2),
            "text": text.strip()[:200],
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "tps": round((usage.get("completion_tokens") or 0) / dt, 1) if dt else 0,
            "finish": choice.get("finish_reason", ""),
        }


manager = EngineManager()
