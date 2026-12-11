"""「显存 + 内存」检查的单元测试（不需要真的跑引擎）。

    python tools/test_memory_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher.probe import memory_verdict  # noqa: E402

GiB = 2 ** 30
MODEL = 32 * GiB
MODEL_PATH = r"C:\AI-Models\basalt_model\Qwen4-35B-A3B-NVFP4.basalt"

failures = []


def case(name, expected, *args, **kwargs):
    status, detail, hint = memory_verdict(*args, **kwargs)
    ok = status == expected
    print(("PASS " if ok else "FAIL ") + name)
    print(f"     {status} · {detail}")
    if hint:
        print(f"     hint: {hint}")
    if not ok:
        failures.append(name)


# 1 没在跑，显存+内存够
case("未运行 · 放得下", "ok", MODEL, 12 * GiB, 40 * GiB,
     running=False, running_model="", model_path=MODEL_PATH)

# 2 没在跑，显存+内存明显不够
case("未运行 · 放不下", "fail", MODEL, 1 * GiB, 2 * GiB,
     running=False, running_model="", model_path=MODEL_PATH)

# 3 已经在跑同一个模型：空闲量很低也必须判 ok（这就是之前的 bug）
case("运行中 · 同一个模型", "ok", MODEL, 0.4 * GiB, 3 * GiB,
     running=True, running_model=MODEL_PATH, model_path=MODEL_PATH,
     vram_used=15.5 * GiB, vram_total=16 * GiB)

# 4 运行中但跑的是另一个模型
case("运行中 · 另一个模型", "warn", MODEL, 0.4 * GiB, 3 * GiB,
     running=True, running_model=r"C:\AI-Models\basalt_model\Other.basalt",
     model_path=MODEL_PATH)

# 5 运行中但不知道加载的是哪个：按同一个模型处理，别误报
case("运行中 · 模型未知", "ok", MODEL, 0.4 * GiB, 3 * GiB,
     running=True, running_model="", model_path=MODEL_PATH)

# 6 没选模型
case("没有选中模型", "info", 0, 10 * GiB, 20 * GiB,
     running=False, running_model="", model_path="")

# 7 路径写法不同但指向同一个文件（大小写/斜杠）
case("运行中 · 路径写法不同", "ok", MODEL, 0.4 * GiB, 3 * GiB,
     running=True, running_model=MODEL_PATH.upper(), model_path=MODEL_PATH.lower())

print()
if failures:
    print("== 失败:", ", ".join(failures), "==")
    raise SystemExit(1)
print("== 全部通过 ==")
