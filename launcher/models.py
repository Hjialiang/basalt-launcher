"""Basalt 启动器：模型管理（扫描、表头校验、手动导入）。"""
from __future__ import annotations

import hashlib
import shutil
import time
from pathlib import Path

from . import packinfo
from . import settings as cfg

MAGIC = b"BASALTMF"
SUPPORTED_VERSIONS = (2, 3)


def file_info(path: Path) -> dict:
    """读 .basalt 头部：magic、格式版本、内含 section 名称、大小。

    支持 v2 单文件，以及 v3 分卷（只接受 -01.basalt 启动卷，并检查其余分卷是否齐全）。
    """
    info = {
        "path": str(path),
        "name": path.stem,
        "size": 0,
        "valid": False,
        "version": None,
        "part": 0,
        "parts": 1,
        "part_paths": [str(path)],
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
        head = packinfo.read_head(path)
    except Exception as exc:      # noqa: BLE001
        info["error"] = str(exc)
        return info

    version = int(head.get("version") or 0)
    info["version"] = version
    info["part"] = int(head.get("part") or 0)
    info["parts"] = int(head.get("parts") or 1)
    if version not in SUPPORTED_VERSIONS:
        info["error"] = f"文件格式版本 {version}，启动器支持 v2 和 v3"
        return info
    if version == 3 and info["part"] != 0:
        info["error"] = "这是分卷模型后面的分卷，请选择 -01.basalt 启动卷"
        return info
    if version == 3:
        paths = list(head.get("part_paths") or [])
        sizes = list(head.get("part_sizes") or [])
        for i, name in enumerate(paths):
            part = Path(name)
            if not part.is_file():
                info["error"] = f"缺少分卷文件：{part.name}"
                return info
            try:
                actual = part.stat().st_size
            except OSError as exc:
                info["error"] = f"读不到分卷 {part.name}：{exc}"
                return info
            if i < len(sizes) and actual < int(sizes[i]):
                info["error"] = f"分卷文件不完整：{part.name}"
                return info
        info["size"] = int(head.get("total") or info["size"])
        info["part_paths"] = paths
        info["name"] = packinfo.pack_stem(path, version)

    info["valid"] = True
    info["sections"] = [s["name"] for s in head.get("sections", [])][:12]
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
            if info.get("version") == 3 and info.get("part", 0) != 0:
                # 分卷的后卷由 -01.basalt 启动卷一起管理，不单独列出来
                continue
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
        })
        out.append(row)

    out.sort(key=lambda r: r["name"].lower())
    return out


def import_path(path_str: str, copy_into: str | None = None) -> tuple[bool, str, dict | None]:
    """登记一个模型文件；copy_into 非空时先复制到该目录（v3 分卷会全部复制）。"""
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        return False, f"文件不存在：{path}", None
    if path.suffix.lower() != ".basalt":
        return False, "只支持 .basalt 模型文件", None

    info = file_info(path)
    if not info["valid"]:
        return False, info["error"] or "模型文件校验失败", None

    if copy_into:
        dest_dir = Path(copy_into)
        dest_dir.mkdir(parents=True, exist_ok=True)
        parts = [Path(q) for q in (info.get("part_paths") or [path])]
        targets = [(src, dest_dir / src.name) for src in parts]
        for src, dest in targets:
            if dest.exists() and dest.resolve() != src.resolve():
                return False, f"目标已存在：{dest}", None
        for src, dest in targets:
            if dest.exists():
                continue
            try:
                shutil.copy2(src, dest)
            except OSError as exc:
                return False, f"复制失败：{exc}", None
        path = dest_dir / path.name
        info = file_info(path)
        if not info["valid"]:
            return False, info["error"] or "复制后的模型文件校验失败", None

    entries = cfg.models_registry()
    if any(str(Path(e["path"]).resolve()).lower() == str(path.resolve()).lower() for e in entries):
        return False, "这个模型已经在列表里了", None

    entry = {
        "id": _entry_id(path),
        "name": info.get("name") or path.stem,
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
            info = file_info(Path(target["path"]))
            for name in (info.get("part_paths") or [target["path"]]):
                Path(name).unlink()
            return True, "已从列表移除并删除文件"
        except OSError as exc:
            return False, f"已从列表移除，但删除文件失败：{exc}"
    return True, "已从列表移除（文件保留）"
