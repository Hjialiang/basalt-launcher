"""Basalt 启动器：热门 .basalt 模型榜单。

默认用 HuggingFace 的公开搜索接口（不需要账号）；填了魔搭令牌则可以切到魔搭榜单。
两边都做 10 分钟缓存。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

MS_API = "https://www.modelscope.cn/api/v1/models"
MS_SITE = "https://www.modelscope.cn/models"
HF_APIS = ("https://hf-mirror.com", "https://huggingface.co")
HF_SITE = "https://huggingface.co"
CACHE_TTL = 600

_cache: dict = {"at": 0.0, "payload": None}


def _get_json(url: str, timeout: float = 20.0):
    req = urllib.request.Request(url, headers={"User-Agent": "basalt-launcher",
                                               "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def _is_basalt(item: dict) -> bool:
    return "basalt" in f"{item.get('name', '')} {item.get('namespace', '')}".lower()


# ---------- HuggingFace（公开，无需账号） ----------
def _huggingface(limit: int) -> dict:
    last_error = ""
    for base in HF_APIS:
        url = f"{base}/api/models?search=basalt&sort=downloads&direction=-1&limit=30"
        try:
            data = _get_json(url, timeout=25)
        except Exception as exc:      # noqa: BLE001
            last_error = f"{base}: {str(exc)[:90]}"
            continue
        if not isinstance(data, list):
            last_error = f"{base}: 返回格式不对"
            continue
        items = []
        for model in data:
            if not isinstance(model, dict):
                continue
            ident = str(model.get("id") or "")
            if not ident:
                continue
            namespace, _, name = ident.partition("/")
            if not name:
                namespace, name = "", ident
            items.append({
                "id": ident,
                "name": name,
                "namespace": namespace,
                "downloads": int(model.get("downloads") or 0),
                "stars": int(model.get("likes") or 0),
                "updated": 0,
                "size": 0,
                "hot": False,
                "url": f"{HF_SITE}/{ident}",
            })
        items = [it for it in items if _is_basalt(it)]
        items.sort(key=lambda it: (it["downloads"], it["stars"]), reverse=True)
        return {"ok": True, "items": items[:limit], "reason": "ok" if items else "empty",
                "source": "huggingface"}
    return {"ok": False, "items": [], "reason": "error", "source": "huggingface",
            "error": last_error or "HuggingFace 不可用"}


# ---------- 魔搭（需要访问令牌） ----------
def _extract_models(node) -> list | None:
    """在返回 JSON 里找出模型数组（按 Name/ModelName 判断）。"""
    if isinstance(node, list):
        if node and isinstance(node[0], dict) and ("Name" in node[0] or "ModelName" in node[0]):
            return node
        for item in node:
            found = _extract_models(item)
            if found is not None:
                return found
    elif isinstance(node, dict):
        for value in node.values():
            found = _extract_models(value)
            if found is not None:
                return found
    return None


def _normalize_ms(model: dict) -> dict:
    name = model.get("Name") or model.get("ModelName") or ""
    namespace = model.get("Path") or ""
    if not namespace:
        org = model.get("Organization") or {}
        namespace = org.get("Name") or org.get("Path") or ""
    ident = f"{namespace}/{name}" if namespace else name
    return {
        "id": ident,
        "name": name,
        "namespace": namespace,
        "downloads": int(model.get("Downloads") or 0),
        "stars": int(model.get("Stars") or 0),
        "updated": int(model.get("LastUpdatedTime") or 0),
        "size": int(model.get("StorageSize") or 0),
        "hot": bool(model.get("IsHot")),
        "url": f"{MS_SITE}/{ident}",
    }


def _modelscope(token: str, limit: int) -> dict:
    payload = {"PageSize": 30, "PageNumber": 1, "SortBy": "Default",
               "Target": "", "SingleCriterion": [], "Name": "basalt"}
    req = urllib.request.Request(
        MS_API, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "Authorization": f"Bearer {token}", "User-Agent": "basalt-launcher"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        reason = "invalid_token" if exc.code in (401, 403) else "error"
        return {"ok": False, "items": [], "reason": reason, "source": "modelscope",
                "error": f"魔搭返回 {exc.code}"}
    except Exception as exc:      # noqa: BLE001
        return {"ok": False, "items": [], "reason": "error", "source": "modelscope",
                "error": str(exc)[:160]}

    models = _extract_models(data) or []
    items = [_normalize_ms(m) for m in models if isinstance(m, dict)]
    items = [it for it in items if it["name"]]
    basalt_only = [it for it in items if _is_basalt(it)]
    if basalt_only:
        items = basalt_only
    items.sort(key=lambda it: (it["downloads"], it["stars"]), reverse=True)
    return {"ok": True, "items": items[:limit], "reason": "ok" if items else "empty",
            "source": "modelscope"}


def hot_models(token: str, source: str = "huggingface", force: bool = False, limit: int = 10) -> dict:
    """按用户在设置里选的来源拉榜；选中的源不可用时临时改用另一个，并在 note 里说明。"""
    now = time.time()
    source = (source or "huggingface").lower()
    if source not in ("huggingface", "modelscope"):
        source = "huggingface"

    if not force and _cache["payload"] and now - _cache["at"] < CACHE_TTL:
        cached = dict(_cache["payload"])
        if cached.get("source") == source:
            cached["cached"] = True
            return cached

    token = (token or "").strip()
    result = None
    note = ""

    order = ["modelscope", "huggingface"] if source == "modelscope" else ["huggingface", "modelscope"]
    for candidate in order:
        if candidate == "modelscope":
            if not token:
                note = note or "魔搭需要访问令牌"
                continue
            result = _modelscope(token, limit)
        else:
            result = _huggingface(limit)

        if result.get("ok") and result.get("items"):
            if candidate != source:
                note = f"{note or '所选来源不可用'}，已临时改用 {('魔搭' if candidate == 'modelscope' else 'HuggingFace')}"
            if note:
                result["note"] = note
            result["requested"] = source
            _cache.update({"at": now, "payload": result})
            return dict(result)
        note = note or result.get("error") or "没有结果"
        result = None

    payload = {"ok": False, "items": [], "reason": "error", "source": source,
               "error": note or "两个来源都不可用"}
    _cache.update({"at": now, "payload": payload})
    return dict(payload)
