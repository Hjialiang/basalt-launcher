"""Basalt 启动器：模型管理（扫描、表头校验、手动导入）。"""
from __future__ import annotations

import hashlib
import shutil
import struct
import time
from pathlib import Path

from . import settings as cfg

MAGIC = b"BASALTMF"
SUPPORTED_VERSION = 2


def file_info(path: Path) -> dict:
    """读 .basalt 头部：magic、格式版本、内含 section 名称、大小。"""
    info = {
        "path": str(path),
        "name": path.stem,
        "size": 0,
        "valid": False,
        "version": None,
        "sections": [],
        "error": "",
    }
    try:
        st = path.stat()
        info["size"] = st.st_size
        info["mtime"] = st.st_mtime
    except OSError as exc:
        info["error"] = f"读不到文件：{exc}"
        return info

    try:
        with path.open("rb") as fh:
            head = fh.read(4096)
    except OSError as exc:
        info["error"] = f"读不到文件：{exc}"
        return info

    if len(head) < 16 or head[:8] != MAGIC:
        info["error"] = "不是 Basalt 模型文件（缺少 BASALTMF 头）"
        return info

    version = struct.unpack_from("<I", head, 8)[0]
    info["version"] = version
    if version != SUPPORTED_VERSION:
        info["error"] = f"文件格式版本 {version}，引擎只读版本 {SUPPORTED_VERSION}"
        return info

    info["valid"] = True
    # section 名字是头部的可打印字符串，形如 tokenizer/merges.txt、vision/mmproj
    names = []
    buf = bytearray()
    for byte in head:
        if 0x20 <= byte < 0x7F:
            buf.append(byte)
        else:
            if len(buf) >= 4:
                text = buf.decode("ascii", "ignore")
                if "/" in text and "." in text and len(text) < 80:
                    names.append(text)
            buf.clear()
    info["sections"] = names[:12]
    return info


def _entry_id(path: Path) -> str:
    return hashlib.sha1(str(path).lower().encode("utf-8")).hexdigest()[:12]


def scan(settings: dict) -> list:
    """合并注册表 + 各模型目录里扫描到的 .basalt。"""
    entries = {e["id"]: e for e in cfg.models_registry()}
    seen_paths = {str(Path(e["path"]).resolve()).lower(): e["id"] for e in entries.values() if e.get("path")}

    for folder in settings.get("models_dirs", []):
        root = Path(folder)
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.basalt")):
            key = str(path.resolve()).lower()
            if key in seen_paths:
                continue
            info = file_info(path)
            eid = _entry_id(path)
            entries[eid] = {
                "id": eid,
                "name": info["name"],
                "path": str(path),
                "added_at": time.time(),
                "source": "scan",
            }
            seen_paths[key] = eid

    out = []
    for entry in entries.values():
        path = Path(entry["path"])
        info = file_info(path) if path.exists() else {
            "path": entry["path"], "name": entry["name"], "size": 0, "valid": False,
            "version": None, "sections": [], "error": "文件已不存在",
        }
        row = dict(entry)
        row.update({
            "exists": path.exists(),
            "size": info["size"],
            "valid": info["valid"],
            "version": info["version"],
            "sections": info["sections"],
            "error": info["error"],
            "mtime": info.get("mtime", 0),
            "current": entry.get("path") == settings.get("last_model"),
        })
        out.append(row)

    out.sort(key=lambda r: r["name"].lower())
    return out


def import_path(path_str: str, copy_into: str | None = None) -> tuple[bool, str, dict | None]:
    """登记一个模型文件；copy_into 非空时先复制到该目录。"""
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        return False, f"文件不存在：{path}", None
    if path.suffix.lower() != ".basalt":
        return False, "只支持 .basalt 模型文件", None

    if copy_into:
        dest_dir = Path(copy_into)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / path.name
        if dest.exists() and dest.resolve() != path.resolve():
            return False, f"目标已存在：{dest}", None
        if not dest.exists():
            try:
                shutil.copy2(path, dest)
            except OSError as exc:
                return False, f"复制失败：{exc}", None
        path = dest

    info = file_info(path)
    if not info["valid"]:
        return False, info["error"] or "模型文件校验失败", None

    entries = cfg.models_registry()
    if any(str(Path(e["path"]).resolve()).lower() == str(path.resolve()).lower() for e in entries):
        return False, "这个模型已经在列表里了", None

    entry = {
        "id": _entry_id(path),
        "name": path.stem,
        "path": str(path),
        "added_at": time.time(),
        "source": "import",
    }
    entries.append(entry)
    cfg.save_models(entries)
    return True, f"已导入 {path.name}", entry


def remove(entry_id: str, delete_file: bool = False) -> tuple[bool, str]:
    entries = cfg.models_registry()
    target = next((e for e in entries if e["id"] == entry_id), None)
    if not target:
        return False, "列表里没有这个模型"
    entries = [e for e in entries if e["id"] != entry_id]
    cfg.save_models(entries)
    if delete_file:
        try:
            Path(target["path"]).unlink()
            return True, "已从列表移除并删除文件"
        except OSError as exc:
            return False, f"已从列表移除，但删除文件失败：{exc}"
    return True, "已从列表移除（文件保留）"
