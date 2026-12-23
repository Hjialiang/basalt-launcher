"""分层规划：把 .basalt 的固定权重/专家池按当前硬件预算分到 显存 / 内存 / 硬盘。

估算依据：
  - 固定权重（dense_i8、head_i8、hc_fp8、drafter 等）常驻显存
  - 专家池按「个」分配：显存放得下多少就放多少，剩下进内存常驻，再剩下留在文件按需读
  - KV 只算全注意力层
"""
from __future__ import annotations

import subprocess

from . import packinfo
from . import telemetry

GiB = 1024 ** 3


def _leftover_engines() -> int:
    """没被本启动器跟踪、却还占着显存的 basalt.exe 进程数。"""
    code, out = _run(["tasklist", "/FI", "IMAGENAME eq basalt.exe", "/NH"])
    if code != 0:
        return 0
    return out.lower().count("basalt.exe")


def _engine_vram_mib() -> int:
    """引擎自己报告的显存占用（nvidia-smi 在这台机器上不给进程级数字）。

    本启动器没在管这个引擎（外部实例）时，直接问端口上的那个。
    """
    try:
        from . import engine as eng
        from . import settings as cfg
        from . import telemetry

        if eng.manager.running():
            base = eng.manager.base_url()
            key = eng.manager.api_key or ""
        else:
            s = cfg.load()
            base = f"http://127.0.0.1:{int(s.get('port') or 8080)}"
            key = str(s.get("api_key") or "")
        data = telemetry.engine_metrics(base, key)
        metrics = data.get("metrics") or {}
        return int(metrics.get("gpu_mem_used") or 0) // (1024 * 1024)
    except Exception:      # noqa: BLE001
        return 0


def _engine_ram_gib() -> float:
    """引擎进程实际占的内存（所有 basalt.exe 的 RSS 之和）。"""
    try:
        import psutil

        total = 0
        for proc in psutil.process_iter(["name", "memory_info"]):
            if (proc.info.get("name") or "").lower() == "basalt.exe":
                info = proc.info.get("memory_info")
                if info:
                    total += info.rss
        return total / GiB
    except Exception:      # noqa: BLE001
        return 0.0


def _vram_by_process() -> tuple[int, int, int]:
    """(总显存 MiB, 已用 MiB, 本引擎占用 MiB)。已用含图形进程。"""
    total = used = 0
    code, out = _run([
        "nvidia-smi",
        "--query-gpu=memory.total,memory.used",
        "--format=csv,noheader,nounits",
    ])
    if code == 0 and out.strip():
        parts = [p.strip() for p in out.strip().splitlines()[0].split(",")]
        try:
            total = int(float(parts[0]))
            used = int(float(parts[1]))
        except (ValueError, IndexError):
            total = used = 0
    return total, used, _engine_vram_mib()


def _run(args: list[str], timeout: float = 10.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, encoding="mbcs",
                              errors="replace", timeout=timeout, creationflags=0x08000000)
        return proc.returncode, proc.stdout or ""
    except Exception:      # noqa: BLE001
        return 1, ""


def _same_path(a: str, b: str) -> bool:
    """两个模型路径是否指向同一个文件。"""
    if not a or not b:
        return False
    from pathlib import Path

    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return a.strip().lower() == b.strip().lower()


def _engine_state(settings: dict) -> tuple[bool, str]:
    """引擎是否在运行（含外部启动的实例），以及它加载的模型路径。"""
    try:
        from . import engine as eng

        state = eng.manager.status(settings)
    except Exception:      # noqa: BLE001
        return False, ""
    running = bool(
        state.get("running")
        or state.get("external")
        or state.get("phase") in ("starting", "ready", "loaded", "external")
    )
    return running, state.get("model_path") or ""


def other_vram_mib(used_mib: int, engine_mib: int, same_model: bool) -> int:
    """「其它程序」占的显存。

    引擎自己占的那部分不能算进去：正在跑的就是这个模型时，这部分显存迟早
    会被它自己用掉（重启后也一样），否则会得出「显存连固定权重都放不下」的
    假警报。桌面/浏览器总会占一点，给 700 MiB 的下限。
    """
    if same_model and engine_mib <= 0:
        return 700
    return max(used_mib - engine_mib, 700)


def _select_gpus(gpus: list[dict], spec: str) -> list[dict]:
    """按 gpu 设置（"0"、"0,1" 或 "all"）挑出要规划的显卡，顺序与设置一致。"""
    by_index: dict[int, dict] = {}
    order: list[int] = []
    for pos, g in enumerate(gpus):
        try:
            idx = int(g.get("index", pos))
        except (TypeError, ValueError):
            continue
        if idx not in by_index:
            by_index[idx] = g
            order.append(idx)
    text = str(spec or "").strip().lower()
    if text == "all":
        return [by_index[i] for i in order]
    chosen: list[int] = []
    for part in text.split(","):
        try:
            idx = int(part.strip())
        except ValueError:
            continue
        if idx in by_index and idx not in chosen:
            chosen.append(idx)
    if not chosen and order:
        chosen = [order[0]]
    return [by_index[i] for i in chosen]


def plan(settings: dict, model_path: str, overrides: dict | None = None) -> dict:
    info = packinfo.load(model_path)
    if not info.get("ok"):
        return {"ok": False, "error": info.get("error", "读不到模型文件")}
    if not info.get("experts_gib") or not (info.get("arch") or {}).get("experts"):
        # 稠密模型（如 Muse Glimmer）没有专家池；当前估算器按 MoE 分专家计算，
        # 不能拿 0 个专家去参与除法/显存分配。交给引擎自己的 --gpu-plan。
        return {"ok": False, "error": "启动器占用预估暂不支持这个模型架构；请用引擎的 basalt --gpu-plan 查看显存占用"}

    o = overrides or {}

    def pick(key: str, default):
        value = o.get(key)
        return default if value in (None, "") else value

    ctx = int(pick("ctx", settings.get("max_context") or 8192))
    kv_type = str(pick("kv", settings.get("kv") or "int8"))
    max_running = int(pick("max_running", settings.get("max_running") or 1))
    vram_reserve = int(pick("vram_reserve_mib", settings.get("vram_reserve_mib") or 700))
    ram_reserve = int(pick("ram_reserve_mib", settings.get("ram_reserve_mib") or 2048))
    expert_cache_raw = pick("expert_cache", settings.get("expert_cache") or "auto")
    gpu_spec = str(pick("gpu", settings.get("gpu") or "0"))
    gpu_mode = str(pick("gpu_mode", settings.get("gpu_mode") or "")).strip().lower()
    try:
        peer_reserve = int(pick("peer_reserve_mib", settings.get("peer_reserve_mib") or 0)) or 600
    except (TypeError, ValueError):
        peer_reserve = 600
    try:
        resident_budget_gib = int(pick("resident_budget_gib", settings.get("resident_budget_gib") or 0))
    except (TypeError, ValueError):
        resident_budget_gib = 0

    arch = info["arch"]
    n_experts = max(int(arch.get("experts") or 0), 1)
    per_expert_gib = info["experts_gib"] / n_experts
    fixed_gib = info["fixed_gib"]
    kv_resident = int(pick("kv_resident", settings.get("kv_resident") or 0))
    kv_total = packinfo.kv_gib(arch, ctx, kv_type)
    resident_cells = min(max(kv_resident, 0), ctx) if kv_resident else 0
    kv_vram = packinfo.kv_gib(arch, resident_cells, kv_type) if resident_cells else kv_total
    kv_ram = max(kv_total - kv_vram, 0.0)

    snap = telemetry.snapshot()
    all_gpus = snap.get("gpus") or []
    sel_gpus = _select_gpus(all_gpus, gpu_spec)
    if not sel_gpus:
        total, used, _ = _vram_by_process()
        sel_gpus = [{"index": 0, "vram_total_mib": total, "vram_used_mib": used}]
    n_gpu = len(sel_gpus)
    vram_total_mib = sum(int(g.get("vram_total_mib") or 0) for g in sel_gpus)
    vram_used_mib = sum(int(g.get("vram_used_mib") or 0) for g in sel_gpus)
    running, running_model = _engine_state(settings)
    same_model = running and (not running_model or _same_path(running_model, model_path))
    # 引擎还要给 CUDA 图 / scratch / 头留地方，实测约 1.5 GiB
    graph_mib = 1536
    vram_total = vram_total_mib / 1024
    gpu_totals_gib = [int(g.get("vram_total_mib") or 0) / 1024 for g in sel_gpus]
    main_budget = 0.0
    peer_budgets: list[float] = []
    per_card_experts: list[int] = []
    if n_gpu <= 1:
        engine_used_mib = _engine_vram_mib()
        # 引擎自己占的显存不算「其它程序」；引擎自报的数字常常就是整卡占用，减完可能为 0
        vram_other_mib = other_vram_mib(vram_used_mib, engine_used_mib, same_model)
        vram_free_budget = max(vram_total - vram_other_mib / 1024 - vram_reserve / 1024 - graph_mib / 1024, 0)
    else:
        # 多卡：正在运行同一个模型时，按每卡桌面基线 700 MiB 算；否则用 nvidia-smi 的已用量
        others = ([700] * n_gpu if same_model else
                  [max(int(g.get("vram_used_mib") or 0), 700) for g in sel_gpus])
        vram_other_mib = sum(others)
        if gpu_mode == "split":
            # 层拆分：每张卡各留显存预留，固定权重和 KV 也分散在各卡（按总预算近似）
            card_budget = sum(
                max(int(g.get("vram_total_mib") or 0) / 1024 - others[i] / 1024 - vram_reserve / 1024, 0)
                for i, g in enumerate(sel_gpus))
            vram_free_budget = max(card_budget - graph_mib / 1024, 0)
        else:
            # peer：主卡留显存预留 + 计算图，其余卡各留 peer-reserve（引擎默认 600）
            # 注意：这里必须用主卡自己的容量，不能把两张卡的总和又算进主卡
            main_budget = max(gpu_totals_gib[0] - others[0] / 1024
                              - vram_reserve / 1024 - graph_mib / 1024, 0)
            peer_budgets = [
                max(gpu_totals_gib[i] - others[i] / 1024 - peer_reserve / 1024, 0)
                for i in range(1, n_gpu)]
            vram_free_budget = main_budget + sum(peer_budgets)

    ram = snap["memory"]
    engine_ram_gib = _engine_ram_gib()          # 引擎已经在跑时，它占的内存要从「已用」里还回来
    ram_avail = ram["available"] / GiB + engine_ram_gib
    ram_budget = max(ram_avail - ram_reserve / 1024 - 1.0 - kv_ram, 0)     # 1 GiB 给锁页拷贝/文件缓存
    if resident_budget_gib > 0:
        ram_budget = min(ram_budget, float(resident_budget_gib))

    room_for_experts = vram_free_budget - fixed_gib - kv_vram
    if room_for_experts <= 0:
        experts_gpu = 0
    else:
        experts_gpu = min(n_experts, int(room_for_experts // per_expert_gib))
    requested_cache = None
    if str(expert_cache_raw).lower() not in ("auto", "", "none"):
        try:
            requested_cache = int(expert_cache_raw)
        except ValueError:
            requested_cache = None
        if requested_cache is not None:
            experts_gpu = min(experts_gpu, max(requested_cache, 0))

    if n_gpu <= 1:
        per_card_experts = [experts_gpu]
    elif gpu_mode != "split":
        # peer：主卡先拿，剩余分给 peer 卡；每张卡按自己的预算分别取整
        main_room = max(main_budget - fixed_gib - kv_vram, 0)
        caps = [int(main_room // per_expert_gib) if per_expert_gib else 0]
        caps += [int(b // per_expert_gib) if per_expert_gib else 0 for b in peer_budgets]
        caps = [max(0, c) for c in caps]
        left = min(experts_gpu, sum(caps))
        for cap in caps:
            take = min(cap, left)
            per_card_experts.append(take)
            left -= take
        experts_gpu = sum(per_card_experts)

    remaining = n_experts - experts_gpu
    # 内存能用多少就放多少（只留系统预留与锁页下限）；设置了常驻专家上限时按上限截断
    ram_room_gib = ram_budget
    experts_ram = min(remaining, int(ram_room_gib // per_expert_gib)) if per_expert_gib else remaining
    experts_ram = max(experts_ram, 0)
    experts_file = n_experts - experts_gpu - experts_ram
    free_room_gib = max(ram_budget - experts_ram * per_expert_gib, 0)

    gpu_used = fixed_gib + experts_gpu * per_expert_gib + kv_vram
    ram_used = experts_ram * per_expert_gib + ram_reserve / 1024
    file_used = experts_file * per_expert_gib
    ple_gib = info["file_gib"]

    # 每张卡单独的估算：peer 下固定权重与 KV 在主卡，专家按各卡预算分配
    cards: list[dict] = []
    for i, g in enumerate(sel_gpus):
        idx = int(g.get("index", i))
        name = str(g.get("name") or "GPU")
        total_gib = round(gpu_totals_gib[i], 1)
        if len(per_card_experts) == n_gpu:
            if i == 0:
                used_gib = fixed_gib + kv_vram + per_card_experts[0] * per_expert_gib
                role, role_label = "main", "主卡"
            else:
                used_gib = per_card_experts[i] * per_expert_gib
                role, role_label = "peer", "peer"
            cards.append({"index": idx, "name": name, "role": role, "role_label": role_label,
                          "total_gib": total_gib, "used_gib": round(used_gib, 2),
                          "experts": per_card_experts[i]})
        else:
            # split：各卡具体层/权重以引擎为准，这里只列卡和容量
            cards.append({"index": idx, "name": name, "role": "split", "role_label": "split",
                          "total_gib": total_gib, "used_gib": None})

    tips = []
    level = "ok"
    if n_gpu > 1:
        mode_name = gpu_mode if gpu_mode in ("peer", "split", "pool") else "peer"
        tips.append(f"多卡按 {mode_name} 模式估算：{n_gpu} 张卡共用显存预算；实际占用以引擎日志为准")
    if same_model:
        tips.append("这个模型正在运行，上面的数字是按当前参数重新加载后的估算")
    leftover = _leftover_engines()
    tracked = False
    try:
        from . import engine as eng

        tracked = eng.manager.running() or bool(eng.manager._external_info)
    except Exception:      # noqa: BLE001
        tracked = False
    if leftover and not tracked:
        tips.append(f"检测到 {leftover} 个没被启动器跟踪的 basalt.exe 还在占显存"
                    "（多半是上次强退留下的），先到「运行」页停止或重启启动器")
    if experts_gpu == 0 and fixed_gib + kv_vram > vram_free_budget:
        level = "fail"
        title = "重启后显存放不下固定权重" if same_model else "显存连固定权重都放不下"
        message = f"需要 {fixed_gib + kv_vram:.1f} GiB（权重 {fixed_gib:.1f} + KV {kv_vram:.1f}），可用只有 {vram_free_budget:.1f} GiB"
        tips.append("降低上下文或把 KV 精度换成 int8/nvfp4")
        tips.append("关掉占用显存的程序（浏览器、其它推理服务）")
    elif experts_file > 0:
        level = "warn"
        title = f"{experts_file} 个专家留在文件里按需读取"
        message = (f"已经把所有能用的内存都给了模型（显存放 {experts_gpu} 个、内存放 {experts_ram} 个），"
                   f"还剩 {experts_file} 个（约 {file_used:.1f} GiB）放不下，只能读盘")
        tips.append("关掉其它占内存/显存的程序，或把「内存预留」再调小一点（当前 "
                    f"{ram_reserve} MiB）给专家腾地方")
        tips.append("把上下文调小（现在 "
                    f"{ctx:,}）也能腾出显存，多放几个专家")
    else:
        title = "全部专家都能放进显存 + 内存"
        message = f"显存 {experts_gpu} 个、内存 {experts_ram} 个，运行时不读专家文件"

    if requested_cache is not None and requested_cache > experts_gpu:
        tips.append(f"指定的专家缓存 {requested_cache} 个超过显存能放下的 {experts_gpu} 个，按 {experts_gpu} 个算")

    return {
        "ok": True,
        "cards": cards,
        "model": {
            "path": info["path"],
            "name": info["name"],
            "size_gib": info["size_gib"],
            "fixed_gib": round(fixed_gib, 2),
            "experts_gib": round(info["experts_gib"], 2),
            "expert_count": n_experts,
            "per_expert_mib": round(per_expert_gib * 1024, 1),
            "layers": arch.get("layers"),
            "attention_layers": arch.get("attention_layers"),
            "ple_gib": round(ple_gib, 2),
            "expert_format": info["meta"].get("expert_format", ""),
        },
        "knobs": {
            "ctx": ctx,
            "kv": kv_type,
            "max_running": max_running,
            "vram_reserve_mib": vram_reserve,
            "ram_reserve_mib": ram_reserve,
            "expert_cache": str(expert_cache_raw),
            "kv_resident": kv_resident,
            "gpu": gpu_spec,
            "gpu_mode": gpu_mode,
            "peer_reserve_mib": peer_reserve,
            "resident_budget_gib": resident_budget_gib,
        },
        "hw": {
            "vram_total_mib": vram_total_mib,
            "vram_other_mib": vram_other_mib,
            "gpu_count": n_gpu,
            "gpu_mode": gpu_mode,
            "ram_total_gib": round(ram["total"] / GiB, 1),
            "ram_available_gib": round(ram_avail, 1),
            "engine_running": running,
            "engine_model_match": same_model,
        },
        "tiers": [
            {
                "key": "gpu",
                "label": "显卡" if n_gpu <= 1 else f"显卡 × {n_gpu}",
                "total_gib": round(vram_total, 1),
                "used_gib": round(gpu_used, 2),
                "parts": [
                    {"label": "固定权重（注意力/头/drafter）", "gib": round(fixed_gib, 2)},
                    {"label": f"专家缓存 · {experts_gpu} 个", "gib": round(experts_gpu * per_expert_gib, 2)},
                    {"label": (f"KV（{kv_type} · 驻留 {resident_cells:,} / {ctx:,} ctx）"
                               if resident_cells else f"KV（{kv_type} · {ctx:,} ctx）"),
                     "gib": round(kv_vram, 3)},
                    {"label": ("其它程序 / 计算图" if n_gpu <= 1 else "其它程序 / 计算图 / 多卡预留"),
                     "gib": round((vram_other_mib + graph_mib) / 1024
                                  + (0 if n_gpu <= 1 else
                                     (n_gpu * vram_reserve if gpu_mode == "split"
                                      else vram_reserve + (n_gpu - 1) * peer_reserve) / 1024), 2)},
                ],
            },
            {
                "key": "ram",
                "label": "内存",
                "total_gib": round(ram["total"] / GiB, 1),
                "used_gib": round(ram_used, 2),
                "parts": [
                    {"label": f"常驻专家 · {experts_ram} 个", "gib": round(experts_ram * per_expert_gib, 2)},
                    *([{"label": "KV 流式（内存）", "gib": round(kv_ram, 3)}] if kv_ram > 0.01 else []),
                    {"label": "系统预留", "gib": round(ram_reserve / 1024, 2)},
                    {"label": "其余程序", "gib": round(max((ram["total"] - ram["available"]) / GiB - engine_ram_gib, 0), 2)},
                ],
            },
            {
                "key": "disk",
                "label": "硬盘 · 按需读取",
                "total_gib": info["size_gib"],
                "used_gib": round(file_used + ple_gib, 2),
                "parts": [
                    {"label": f"留在文件的专家 · {experts_file} 个", "gib": round(file_used, 2)},
                    {"label": "n-gram 表（PLE，流式读）", "gib": round(ple_gib, 2)},
                ],
            },
        ],
        "verdict": {"level": level, "title": title, "message": message, "tips": tips[:3]},
    }
