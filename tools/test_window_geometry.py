"""窗口自适应尺寸的单元测试（不需要真的开窗口）。

    python tools/test_window_geometry.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from launcher import window  # noqa: E402

failures: list[str] = []


def case(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


def mon(work_w: int, work_h: int, scale: float = 1.0, x: int = 0, y: int = 0,
        device: str = r"\\.\DISPLAY1", primary: bool = True) -> dict:
    return {
        "device": device, "primary": primary,
        "bounds": (x, y, int(work_w), int(work_h + 60 * scale)),
        "work": (x, y, int(work_w), int(work_h)),
        "dpi": int(round(96 * scale)), "scale": scale,
    }


# 常见屏幕/缩放下，窗口必须完整落在工作区内
for name, work_w, work_h, scale, expect in [
    ("4K 300%", 3840, 2040, 3.0, (1152, 584)),
    ("1080p 125%", 1920, 1000, 1.25, (1382, 688)),
    ("1366x768 125%", 1366, 728, 1.25, (983, 500)),
    ("1280x720 150%", 1280, 680, 1.5, (768, 405)),
    ("1080p 100%", 1920, 1040, 1.0, (1560, 894)),
]:
    m = mon(work_w, work_h, scale)
    w, h = window._fit_size(m)
    work_w_dip = work_w / scale
    work_h_dip = work_h / scale
    case(f"{name}: 默认尺寸 {w}x{h} DIP", (w, h) == expect, f"期望 {expect}")
    case(f"{name}: 不超出工作区", w <= work_w_dip and h <= work_h_dip,
         f"工作区 {work_w_dip:.0f}x{work_h_dip:.0f} DIP")

# 竖屏
m = mon(1080, 1880, 1.0)
w, h = window._fit_size(m)
case("竖屏 1080x1920: 放得下", w <= 1080 and h <= 1880 and w >= 720 and h >= 480, f"{w}x{h}")

# 极小屏不能强行用 900x640 下限撑出屏幕
m = mon(800, 540, 1.0)
w, h = window._fit_size(m)
case("800x600 小屏: 不超出工作区", w <= 776 and h <= 492, f"{w}x{h}")

# Windows 快照里 4K 300% 实际值
m = mon(3840, 2040, 3.0)
w, h = window._fit_size(m)
case("4K 300%: 物理像素 3456x1752", (w, h) == (1152, 584) and w * 3 == 3456 and h * 3 == 1752,
     f"{w}x{h} DIP -> {w * 3}x{h * 3} px")

# 保存的尺寸小于默认：保留用户尺寸
m = mon(3840, 2040, 3.0)
saved = {"width": 960, "height": 520, "x": 40, "y": 30, "monitor": r"\\.\DISPLAY1"}
w, h = window._fit_size(m, saved)
case("保存的较小尺寸: 保留", (w, h) == (960, 520), f"{w}x{h}")
rect = window._saved_rect(saved, m)
case("保存几何: 物理换算", rect[:4] == (120, 90, 2880, 1560), str(rect[:4]))

# 保存的几何超出工作区：夹回工作区
saved = {"width": 5000, "height": 5000, "x": 5000, "y": 5000, "monitor": r"\\.\DISPLAY1"}
x, y, w_phys, h_phys, w_dip, h_dip = window._saved_rect(saved, m)
wx, wy, ww, wh = m["work"]
case("超大保存几何: 夹回工作区", wx <= x and wy <= y and x + w_phys <= wx + ww
     and y + h_phys <= wy + wh, f"{(x, y, w_phys, h_phys)}")
case("超大保存几何: 仍然可读", w_dip >= 720 and h_dip >= 480, f"{w_dip}x{h_dip}")

# 显示器被拔掉：回主屏
other = mon(1920, 1000, 1.25, device=r"\\.\DISPLAY2", primary=False)
main = mon(3840, 2040, 3.0)
picked = window._monitor_for_saved({"width": 900, "height": 600, "monitor": r"\\.\DISPLAY9"}, [other, main])
case("保存的显示器不在: 回主屏", picked is main, str(picked.get("device")))

# 混合 DPI 多屏：用保存显示器自己的 DPI 换算
secondary = mon(1920, 1000, 1.25, x=3840, y=0, device=r"\\.\DISPLAY2", primary=False)
saved = {"width": 1000, "height": 600, "x": 100, "y": 20, "monitor": r"\\.\DISPLAY2"}
picked = window._monitor_for_saved(saved, [main, secondary])
x, y, w_phys, h_phys, _, _ = window._saved_rect(saved, picked)
case("混合 DPI: 在副屏按副屏 125% 换算",
     (x, y, w_phys, h_phys) == (3840 + 125, 25, 1250, 750), str((x, y, w_phys, h_phys)))

print()
if failures:
    print(f"{len(failures)} 项失败: {failures}")
    sys.exit(1)
print("全部通过")
