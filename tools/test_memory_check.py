"""「显存 + 内存」检查的单元测试（不需要真的跑引擎）。

    python tools/test_memory_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher.probe import memory_verdict  # noqa: E402
from launcher.planner import other_vram_mib  # noqa: E402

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
print("--- 占用预估：其它程序显存 ---")


def vram_case(name, used, engine, same, expected):
    got = other_vram_mib(used, engine, same)
    ok = got == expected
    print(("PASS " if ok else "FAIL ") + f"{name}: {got} MiB（期望 {expected}）")
    if not ok:
        failures.append(name)


# 引擎在跑同一个模型但没自报占用：不能把整卡占用都算成「其它程序」
vram_case("同模型 · 引擎占用未知", 15600, 0, True, 700)
# 引擎在跑别的模型：它的占用要算进去
vram_case("其它模型 · 引擎占用未知", 15600, 0, False, 15600)
# 引擎自报 15000 MiB，整卡 15600：剩 600 按 700 下限
vram_case("同模型 · 引擎自报占用", 15600, 15000, True, 700)
# 引擎自报超过整卡占用（引擎常报整卡）：按 700 下限
vram_case("同模型 · 引擎自报整卡", 15600, 16000, True, 700)
# 空闲机器
vram_case("没跑引擎", 900, 0, False, 900)

print()
if failures:
    print("== 失败:", ", ".join(failures), "==")
    raise SystemExit(1)
print("== 全部通过 ==")
