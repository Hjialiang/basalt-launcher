"""读取 .basalt 打包文件：section 表 + meta（架构参数），并归类成规划用的几块。"""
from __future__ import annotations

import json
import struct
import threading
from pathlib import Path

MAGIC = b"BASALTMF"
HEADER = struct.Struct("<8sIIQ40s")
ENTRY = struct.Struct("<64sQQ32s16s")
HEADER_BYTES = 64 << 10

_cache: dict = {}
_lock = threading.Lock()
GiB = 1024 ** 3

# 常驻显存/内核侧的部分（不算专家池）
FIXED_PARTS = ("dense", "dense_i8", "head_i8", "hc_fp8", "dflash2",
               "mtp/dense", "mtp/experts")
# 只在需要时从文件流式读取，不常驻内存
FILE_PARTS = ("gguf", "vision/mmproj", "vision/text_vocab", "meta")
# 小索引/词表
TINY_PARTS = ("dense.index", "mtp/dense.index", "mtp/draft_vocab", "experts.layout",
              "tokenizer/merges.txt", "tokenizer/token_type.json", "tokenizer/tokenizer.json",
              "tokenizer/vocab.json")


def _read_head(path: Path) -> dict:
    with path.open("rb") as fh:
        head = fh.read(HEADER_BYTES)
    if len(head) < HEADER.size:
        raise ValueError("文件太短")
    magic, version, count, total, _res = HEADER.unpack_from(head, 0)
    if magic != MAGIC:
        raise ValueError("不是 .basalt 文件")
    sections = []
    for i in range(min(count, 511)):
        name_b, off, size, _digest, _extra = ENTRY.unpack_from(head, HEADER.size + i * ENTRY.size)
        name = name_b.split(b"\0", 1)[0].decode("utf-8", "replace")
        if not name:
            continue
        sections.append({"name": name, "offset": off, "size": size})
    return {"version": version, "total": total, "sections": sections}


def _read_meta(path: Path, section: dict) -> dict:
    try:
        with path.open("rb") as fh:
            fh.seek(section["offset"])
            raw = fh.read(section["size"])
        return json.loads(raw.decode("utf-8"))
    except Exception:      # noqa: BLE001
        return {}


def load(path: str | Path) -> dict:
    """解析并缓存（按路径 + mtime + size）。"""
    p = Path(path)
    try:
        st = p.stat()
    except OSError as exc:
        return {"ok": False, "error": f"读不到文件：{exc}"}
    key = str(p).lower()
    stamp = (st.st_mtime, st.st_size)
    with _lock:
        hit = _cache.get(key)
        if hit and hit["stamp"] == stamp:
            return hit["data"]

    try:
        head = _read_head(p)
    except Exception as exc:      # noqa: BLE001
        return {"ok": False, "error": str(exc)}

    sections = {s["name"]: s for s in head["sections"]}
    meta = _read_meta(p, sections["meta"]) if "meta" in sections else {}
    kv = meta.get("gguf_kv") or {}

    def gib(name: str) -> float:
        sec = sections.get(name)
        return sec["size"] / GiB if sec else 0.0

    fixed = sum(gib(n) for n in FIXED_PARTS)
    tiny = sum(gib(n) for n in TINY_PARTS)
    experts = gib("experts")
    gguf = gib("gguf")
    total = head["total"] / GiB

    arch = {
        "layers": kv.get("qwen4exp.block_count") or kv.get("general.block_count") or 0,
        "experts": kv.get("qwen4exp.expert_count") or 0,
        "experts_used": kv.get("qwen4exp.expert_used_count") or 0,
        "embedding": kv.get("qwen4exp.embedding_length") or 0,
        "expert_ff": kv.get("qwen4exp.expert_feed_forward_length") or 0,
        "kv_heads": kv.get("qwen4exp.attention.head_count_kv") or 0,
        "value_len": kv.get("qwen4exp.attention.value_length") or 0,
        "recurrent": kv.get("qwen4exp.attention.recurrent_layers") or [],
        "arch": kv.get("general.architecture") or "",
    }
    arch["attention_layers"] = sum(1 for v in arch["recurrent"] if v is False) or arch["layers"]

    data = {
        "ok": True,
        "path": str(p),
        "name": p.stem,
        "size_gib": round(total, 2),
        "version": head["version"],
        "fixed_gib": round(fixed + tiny, 3),
        "experts_gib": round(experts, 3),
        "file_gib": round(gguf, 3),
        "per_expert_mib": round(experts * 1024 / arch["experts"], 2) if arch["experts"] else 0,
        "arch": arch,
        "sections": [{"name": s["name"], "gib": round(s["size"] / GiB, 3)} for s in head["sections"]],
        "meta": {
            "format": meta.get("format", ""),
            "name": meta.get("name", ""),
            "expert_format": ((meta.get("checkpoint") or {}).get("experts") or {}).get("format", ""),
        },
    }
    with _lock:
        _cache[key] = {"stamp": stamp, "data": data}
    return data


def kv_gib(arch: dict, ctx: int, kv_type: str = "int8") -> float:
    """估算 KV 占用：只算全注意力层（混合模型里的 SSM 层不按 token 存 KV）。"""
    layers = arch.get("attention_layers") or arch.get("layers") or 0
    kv_heads = arch.get("kv_heads") or 0
    vlen = arch.get("value_len") or 0
    if not (layers and kv_heads and vlen):
        return 0.0
    per_value = {"fp16": 2.0, "int8": 1.0625, "nvfp4": 0.5625, "q4_0": 0.5625,
                 "k8v4": 0.7969, "k8v5": 0.7070, "fp8": 0.6}.get(kv_type, 1.0625)
    tokens = max(int(ctx or 0), 1)
    return tokens * layers * kv_heads * vlen * 2 * per_value / GiB
