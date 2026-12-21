"""Synthetic v3 multi-part .basalt pack tests for launcher parsers."""
import hashlib
import importlib.util
import json
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
from launcher import models, packinfo

MAGIC = b"BASALTMF"
HEADER = struct.Struct("<8sIIQBB6s32s")
ENTRY = struct.Struct("<64sQQ32sB15s")
PART = struct.Struct("<Q32s")
HB = 64 << 10
failures = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


def section_entry(name, data, part, offset):
    return ENTRY.pack(name.encode(), offset, len(data), hashlib.sha256(data).digest(), part, b"\0" * 15)


def make_pack(root: Path):
    pack_id = b"P" * 32
    meta = json.dumps({
        "format": "basalt", "name": "DemoPack",
        "gguf_kv": {
            "general.architecture": "qwen4exp", "general.block_count": 4,
            "qwen4exp.block_count": 4, "qwen4exp.expert_count": 2,
            "qwen4exp.expert_used_count": 1, "qwen4exp.attention.head_count_kv": 2,
            "qwen4exp.attention.value_length": 16,
            "qwen4exp.attention.recurrent_layers": [True, False, True, False],
            "qwen4exp.embedding_length": 64, "qwen4exp.expert_feed_forward_length": 128,
        },
        "checkpoint": {"experts": {"format": "nvfp4"}},
    }, ensure_ascii=False).encode()
    dense = b"D" * 256
    experts = b"E" * 1024
    p1 = root / "demo-01.basalt"
    p2 = root / "demo-02.basalt"
    off1 = HB
    off2_meta = HB
    off2_exp = off2_meta + len(meta)
    size2 = off2_exp + len(experts)
    size1 = off1 + len(dense)
    h1 = HEADER.pack(MAGIC, 3, 3, size1, 0, 1, b"\0" * 6, pack_id)
    h1 += section_entry("dense", dense, 0, off1)
    h1 += section_entry("meta", meta, 1, off2_meta)
    h1 += section_entry("experts", experts, 1, off2_exp)
    h1 += PART.pack(size2, pack_id)
    p1.write_bytes(h1.ljust(HB, b"\0") + dense)
    h2 = HEADER.pack(MAGIC, 3, 1, size2, 1, 1, b"\0" * 6, pack_id)
    h2 += section_entry("meta", meta, 1, off2_meta)
    p2.write_bytes(h2.ljust(HB, b"\0") + meta + experts)
    return p1, p2, meta, dense, experts


with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    p1, p2, meta, dense, experts = make_pack(root)
    info = packinfo.load(p1)
    check("packinfo v3 load ok", info.get("ok") is True, str(info.get("error", "")))
    check("packinfo v3 version/parts", info.get("version") == 3 and info.get("parts") == 2, str({k: info.get(k) for k in ("version", "parts")}))
    check("packinfo v3 name/size", info.get("name") == "demo" and info.get("size_gib") == round((p1.stat().st_size + p2.stat().st_size) / 2**30, 2), f"{info.get('name')} {info.get('size_gib')}")
    check("packinfo v3 sections across parts", info.get("experts_gib") == round(len(experts) / 2**30, 3) and info.get("fixed_gib", 0) >= 0, str(info.get("sections")))
    check("packinfo v3 meta read from part 2", info.get("meta", {}).get("name") == "DemoPack" and info.get("arch", {}).get("layers") == 4, str(info.get("meta")))
    check("packinfo v3 meta expert format", info.get("meta", {}).get("expert_format") == "nvfp4", str(info.get("meta")))
    bad = packinfo.load(p2)
    check("packinfo rejects part 2", bad.get("ok") is False and "01" in bad.get("error", ""), bad.get("error", ""))

    fi = models.file_info(p1)
    check("models.file_info v3 valid", fi["valid"] and fi["version"] == 3 and fi["parts"] == 2 and fi["name"] == "demo", str(fi))
    check("models.file_info v3 total size", fi["size"] == p1.stat().st_size + p2.stat().st_size, str(fi["size"]))
    fi2 = models.file_info(p2)
    check("models.file_info part 2 invalid", not fi2["valid"] and "01" in fi2["error"], fi2["error"])

    # missing and truncated companion parts
    missing = root / "missing-01.basalt"
    missing.write_bytes(p1.read_bytes())
    fm = models.file_info(missing)
    check("models.file_info missing part", not fm["valid"] and "缺少分卷" in fm["error"], fm["error"])
    (root / "missing-02.basalt").write_bytes(p2.read_bytes()[:100])
    ft = models.file_info(missing)
    check("models.file_info truncated part", not ft["valid"] and "不完整" in ft["error"], ft["error"])

    # scan skips follow-up parts
    saved_reg = models.cfg.models_registry
    saved_save = models.cfg.save_models
    models.cfg.models_registry = lambda: []
    try:
        rows = models.scan({"models_dirs": [str(root)]})
    finally:
        models.cfg.models_registry = saved_reg
    names = [r["name"] for r in rows]
    check("scan lists one v3 pack only", names.count("demo") == 1 and "missing" not in names and all(not n.endswith("-02") for n in names), str(names))

    # import copies all parts and remove deletes all parts
    src = root / "src"
    dst = root / "dst"
    src.mkdir()
    (src / p1.name).write_bytes(p1.read_bytes())
    (src / p2.name).write_bytes(p2.read_bytes())
    stored = []
    models.cfg.models_registry = lambda: stored
    models.cfg.save_models = lambda entries: stored.__setitem__(slice(None), entries)
    try:
        ok, msg, entry = models.import_path(str(src / p1.name), str(dst))
        check("import v3 copies all parts", ok and entry and (dst / p1.name).exists() and (dst / p2.name).exists(), msg)
        ok2, msg2, _ = models.import_path(str(src / p2.name))
        check("import rejects part 2", not ok2 and "01" in msg2, msg2)
        ok3, msg3 = models.remove(entry["id"], delete_file=True)
        check("remove deletes all parts", ok3 and not (dst / p1.name).exists() and not (dst / p2.name).exists(), msg3)
    finally:
        models.cfg.models_registry = saved_reg
        models.cfg.save_models = saved_save

# real v2 pack still parses
real = Path(r"C:\AI-Models\basalt_model\Qwen4-35B-A3B-NVFP4.basalt")
if real.exists():
    i2 = packinfo.load(real)
    check("real v2 pack still loads", i2.get("ok") is True and i2.get("version") == 2 and i2.get("parts") == 1, str(i2.get("error", "")))
    check("real v2 model metadata", i2.get("arch", {}).get("layers") == 40 and i2.get("meta", {}).get("expert_format") == "nvfp4", str(i2.get("arch")))
    f2 = models.file_info(real)
    check("real v2 file_info valid", f2["valid"] and f2["version"] == 2, str(f2))

print()
if failures:
    print("FAILED:", failures)
    sys.exit(1)
print("ALL PASS")
