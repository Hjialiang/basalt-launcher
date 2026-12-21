"""读取 .basalt 打包文件（v2 单文件 / v3 分卷）：section 表 + meta，并归类成规划用的几块。"""
from __future__ import annotations

import json
import struct
import threading
from pathlib import Path

MAGIC = b"BASALTMF"
# v2 (single file)
LEGACY_HEADER = struct.Struct("<8sIIQ40s")
LEGACY_ENTRY = struct.Struct("<64sQQ32s16s")
# v3 (a pack in parts; part 1 carries the index, later parts carry their own sections)
HEADER = struct.Struct("<8sIIQBB6s32s")
ENTRY = struct.Struct("<64sQQ32sB15s")
PART = struct.Struct("<Q32s")
HEADER_BYTES = 64 << 10
FIRST_SUFFIX = "-01.basalt"
SUPPORTED_VERSIONS = (2, 3)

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


def _sections_from_table(head: bytes, count: int, legacy: bool) -> list[dict]:
    sections: list[dict] = []
    entry = LEGACY_ENTRY if legacy else ENTRY
    base = LEGACY_HEADER.size if legacy else HEADER.size
    for i in range(count):
        pos = base + i * entry.size
        if pos + entry.size > len(head):
            break
        if legacy:
            name_b, off, size, _digest, _extra = LEGACY_ENTRY.unpack_from(head, pos)
            part = 0
        else:
            name_b, off, size, _digest, part, _extra = ENTRY.unpack_from(head, pos)
        name = name_b.split(b"\0", 1)[0].decode("utf-8", "replace")
        if name:
            sections.append({"name": name, "part": int(part), "offset": int(off), "size": int(size)})
    return sections


def read_head(path: str | Path) -> dict:
    """Parse the 64 KiB header of a v2 file or a v3 pack's part 1."""
    p = Path(path)
    with p.open("rb") as fh:
        head = fh.read(HEADER_BYTES)
    if len(head) < 16 or head[:8] != MAGIC:
        raise ValueError("不是 .basalt 文件")
    version = struct.unpack_from("<I", head, 8)[0]
    if version == 2:
        if len(head) < LEGACY_HEADER.size:
            raise ValueError("文件太短")
        _magic, _ver, count, total, _res = LEGACY_HEADER.unpack_from(head, 0)
        sections = _sections_from_table(head, min(int(count), 511), True)
        return {
            "version": 2, "total": int(total), "sections": sections,
            "part": 0, "extra": 0, "parts": 1,
            "part_paths": [str(p)], "part_sizes": [int(total)],
        }
    if version != 3:
        raise ValueError(f"文件格式版本 {version} 不受支持（启动器支持 v2 和 v3）")
    if len(head) < HEADER.size:
        raise ValueError("文件太短")
    _magic, _ver, count, file_bytes, part, extra, _res, _pack_id = HEADER.unpack_from(head, 0)
    max_sections = (HEADER_BYTES - HEADER.size) // ENTRY.size
    if count > max_sections:
        raise ValueError("section 表损坏")
    sections = _sections_from_table(head, int(count), False)
    for sec in sections:
        if sec["part"] > extra:
            raise ValueError(f"section {sec['name']} 指向不存在的分卷")
    if part != 0:
        # A later part lists only its own sections.  Callers reject it as a start model.
        return {
            "version": 3, "total": int(file_bytes), "sections": sections,
            "part": int(part), "extra": int(extra), "parts": int(extra) + 1,
            "part_paths": [str(p)], "part_sizes": [int(file_bytes)],
        }
    later_sizes: list[int] = []
    table_end = HEADER.size + int(count) * ENTRY.size
    if table_end + int(extra) * PART.size > HEADER_BYTES:
        raise ValueError("分卷表损坏")
    for i in range(int(extra)):
        size, _pid = PART.unpack_from(head, table_end + i * PART.size)
        later_sizes.append(int(size))
    if extra:
        if not p.name.endswith(FIRST_SUFFIX):
            raise ValueError("分卷模型请选择以 -01.basalt 结尾的启动卷")
        prefix = p.name[:-len(FIRST_SUFFIX)]
        paths = [str(p)] + [str(p.with_name(f"{prefix}-{i + 2:02d}.basalt"))
                            for i in range(int(extra))]
    else:
        paths = [str(p)]
    sizes = [int(file_bytes)] + later_sizes
    return {
        "version": 3, "total": sum(sizes), "sections": sections,
        "part": 0, "extra": int(extra), "parts": len(paths),
        "part_paths": paths, "part_sizes": sizes,
    }


def pack_stem(path: str | Path, version: int) -> str:
    stem = Path(path).stem
    if version == 3 and stem.lower().endswith("-01"):
        stem = stem[:-3]
    return stem


def _read_section(parts: list[Path], section: dict, version: int):
    part = int(section.get("part") or 0)
    file = parts[part] if version == 3 and part < len(parts) else parts[0]
    with file.open("rb") as fh:
        fh.seek(int(section["offset"]))
        raw = fh.read(int(section["size"]))
    return json.loads(raw.decode("utf-8"))


def load(path: str | Path) -> dict:
    """解析并缓存（按路径 + 所有分卷的 mtime/size）。"""
    p = Path(path)
    try:
        head = read_head(p)
        part_paths = [Path(q) for q in head["part_paths"]]
        stamp = []
        for q in part_paths:
            if not q.is_file():
                return {"ok": False, "error": f"缺少分卷文件：{q.name}"}
            st = q.stat()
            stamp.append((str(q).lower(), st.st_mtime_ns, st.st_size))
        stamp = tuple(stamp)
    except Exception as exc:      # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    key = str(p).lower()
    with _lock:
        hit = _cache.get(key)
        if hit and hit["stamp"] == stamp:
            return hit["data"]

    version = int(head["version"])
    if version == 3:
        if head["part"] != 0:
            return {"ok": False, "error": "这是分卷模型后面的分卷，请选择 -01.basalt 启动卷"}
        for i, q in enumerate(part_paths):
            if not q.is_file():
                return {"ok": False, "error": f"缺少分卷文件：{q.name}"}
            if q.stat().st_size < head["part_sizes"][i]:
                return {"ok": False, "error": f"分卷文件不完整：{q.name}"}

    sections = {s["name"]: s for s in head["sections"]}
    try:
        meta = _read_section(part_paths, sections["meta"], version) if "meta" in sections else {}
    except Exception:      # noqa: BLE001
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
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
        "name": pack_stem(p, version),
        "size_gib": round(total, 2),
        "version": version,
        "parts": len(part_paths),
        "part_paths": [str(q) for q in part_paths],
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
