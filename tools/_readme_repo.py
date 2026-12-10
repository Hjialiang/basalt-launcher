"""README 增加「仓库 vs 工作区」一节。"""
from pathlib import Path

root = Path(r"C:\AI-Models\git\basalt-launcher")

zh_section = """## 仓库与工作区

源码和运行环境分开放，互不干扰：

| 位置 | 角色 | 内容 |
| --- | --- | --- |
| `C:\\AI-Models\\git\\basalt-launcher` | **代码仓库**（git） | 源码、文档、截图、开发工具；只在这里提交 |
| `C:\\AI-Models\\basalt-launcher` | **工作区**（部署 + 运行） | 启动器源码副本 + `data\\`（设置/日志/运行配置/Edge 配置）+ 快捷方式；没有 `.git` |

改完代码后同步到工作区：

```powershell
powershell -ExecutionPolicy Bypass -File tools\\deploy.ps1
# 或指定别的目标
powershell -ExecutionPolicy Bypass -File tools\\deploy.ps1 -Target D:\\Basalt\\launcher
```

脚本只覆盖源码文件（`app.py`、`launcher/`、`web/`、脚本与文档），**不动 `data\\` 和 `*.lnk`**；如果工作区还残留 `docs/`、`tools/` 之类的仓库专用内容，会顺手删掉。目标是 git 仓库时脚本会直接拒绝。

日常用法：在仓库里改 → 提交 → `deploy.ps1` → 重启工作区里的启动器验证。

"""

en_section = """## Repository vs workspace

Source and the running copy live in separate folders:

| Path | Role | Contents |
| --- | --- | --- |
| `C:\\AI-Models\\git\\basalt-launcher` | **repo** (git) | sources, docs, screenshots, dev tools; commit here only |
| `C:\\AI-Models\\basalt-launcher` | **workspace** (deploy + run) | copy of the launcher sources + `data\\` (settings, logs, run configs, Edge profile) + shortcuts; no `.git` |

Deploy after changing code:

```powershell
powershell -ExecutionPolicy Bypass -File tools\\deploy.ps1
# or another target
powershell -ExecutionPolicy Bypass -File tools\\deploy.ps1 -Target D:\\Basalt\\launcher
```

It copies source files only (`app.py`, `launcher/`, `web/`, scripts and docs) and never touches `data\\` or `*.lnk`. Repo-only folders such as `docs/` or `tools/` are removed from the workspace if present, and the script refuses to deploy into a git repository.

"""

zh = root / "README.md"
s = zh.read_text(encoding="utf-8")
if "## 仓库与工作区" not in s:
    marker = "## 项目结构"
    s = s.replace(marker, zh_section + marker, 1)
    zh.write_text(s, encoding="utf-8")
    print("README.md 已加章节")

en = root / "README.en.md"
t = en.read_text(encoding="utf-8")
if "## Repository vs workspace" not in t:
    marker = "## Project layout"
    t = t.replace(marker, en_section + marker, 1)
    en.write_text(t, encoding="utf-8")
    print("README.en.md 已加章节")

print("tools 目录:", sorted(p.name for p in (root / "tools").iterdir()))
