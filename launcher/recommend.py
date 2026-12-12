"""按模型 + 显卡给出启动参数建议（实测数据，见 docs/bench-qwen4-params.json）。"""
from __future__ import annotations

from pathlib import Path

# 实测环境：RTX 5060 Ti 16 GB / 32 GB 内存 / Basalt 0.7.3 / Qwen4-35B-A3B-NVFP4
# 方法：max-context 262144，每次请求带随机前缀绕开前缀缓存，取两次中位数。
PRESETS = [
    {
        "id": "qwen4-35b-a3b-16gb",
        "label": "Qwen4-35B-A3B · 16 GB 显卡",
        "match": ("qwen4-35b-a3b",),
        "vram_gib": (13.0, 20.5),
        "min_ram_gib": 28.0,          # 总内存门槛（文档口径）
        "ple_ram_avail_gib": 19.0,    # 启动时至少还要有这么多空闲内存才把 n-gram 表放 RAM
        "settings": {
            "kv": "nvfp4",
            "kv_resident": 0,
            "ple_io": "direct",
            "max_running": 1,
            "max_context": 262144,
            "vram_reserve_mib": 512,
            "ram_reserve_mib": 1024,
            "spec": 4,
            "expert_cache": "auto",
            "vision": "dynamic",
        },
        "measured": {
            "decode_tps": 183.3,
            "prompt_tps": 861.0,
            "ttft_ms": 227.4,
            "baseline_decode_tps": 171.1,
            "baseline_prompt_tps": 834.9,
            "baseline_ttft_ms": 236.1,
        },
        "note": ("16 GB 显卡实测：解码 183 tok/s、预填充 861 tok/s（比 int8 直读快 7%）。"
                 "内存很充裕时把「专家表读取」改成 ram 可到 193 tok/s，但 32 GB 内存加载时容易吃紧"),
    },
]

LOW_RAM_NOTE = "内存偏紧：n-gram 表改为按需读盘（ple-io direct），速度会略低，但不会被加载时的内存不足打断"


def suggest(model_name: str, vram_gib: float, ram_gib: float,
            ram_avail_gib: float | None = None) -> dict | None:
    """返回匹配的推荐预设；没有就返回 None。

    ple-io ram 会把 10.7 GiB 的 n-gram 表锁进内存，所以要看「当前可用内存」，
    只看总容量会在浏览器/其它程序占用较多时加载失败。
    """
    name = (model_name or "").lower()
    for preset in PRESETS:
        if not any(key in name for key in preset["match"]):
            continue
        low, high = preset["vram_gib"]
        if not (low <= vram_gib <= high):
            continue
        settings = dict(preset["settings"])
        note = preset["note"]
        avail = ram_gib if ram_avail_gib is None else ram_avail_gib
        # 预设本身就是 direct，这里只保留未来切换 ram 时的降级入口
        if settings.get("ple_io") == "ram" and (ram_gib < preset["min_ram_gib"]
                                                or avail < preset["ple_ram_avail_gib"]):
            settings["ple_io"] = "direct"
            note = f"{note}；{LOW_RAM_NOTE}"
        return {
            "id": preset["id"],
            "label": preset["label"],
            "settings": settings,
            "measured": preset["measured"],
            "note": note,
        }
    return None


def model_display_name(model_path: str) -> str:
    return Path(model_path or "").stem
