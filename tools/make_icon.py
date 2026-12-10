"""生成 Basalt 启动器图标：玄武岩柱阵 + 蓝色炉心 + 播放三角，透明底。

几何沿用 Basalt 官方 mark（serve/web/mark.svg）的七元六边形排布；
底透明，柱身用中性灰（浅色/深色桌面背景上都能看清）。
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

S = 1024
UNIT = S / 64.0

# 透明底：柱身用中性灰，深浅两种背景都能读
COLUMNS = [
    ("24.21,10.40 31.22,14.45 31.22,22.55 24.21,26.60 17.19,22.55 17.19,14.45", (107, 119, 130)),
    ("39.79,10.40 46.81,14.45 46.81,22.55 39.79,26.60 32.78,22.55 32.78,14.45", (94, 106, 118)),
    ("16.41,23.90 23.43,27.95 23.43,36.05 16.41,40.10 9.40,36.05 9.40,27.95", (82, 93, 104)),
    ("47.59,23.90 54.60,27.95 54.60,36.05 47.59,40.10 40.57,36.05 40.57,27.95", (94, 106, 118)),
    ("24.21,37.40 31.22,41.45 31.22,49.55 24.21,53.60 17.19,49.55 17.19,41.45", (94, 106, 118)),
    ("39.79,37.40 46.81,41.45 46.81,49.55 39.79,53.60 32.78,49.55 32.78,41.45", (82, 93, 104)),
]
CENTER = "32.00,23.90 39.01,27.95 39.01,36.05 32.00,40.10 24.99,36.05 24.99,27.95"
EMBER = ((143, 181, 255), (65, 118, 230), (43, 79, 168))   # 亮蓝 -> 深蓝
PLAY = (14, 17, 20, 255)
PLAY_POINTS = "28.60,26.40 38.60,32.00 28.60,37.60"


def points(spec: str) -> list[tuple[float, float]]:
    out = []
    for pair in spec.split():
        x, y = pair.split(",")
        out.append((float(x) * UNIT, float(y) * UNIT))
    return out


def gradient_hex(img: Image.Image, poly: list[tuple[float, float]]) -> Image.Image:
    """沿对角线铺 EMBER 渐变，再用六边形遮罩贴回去。"""
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon(poly, fill=255)

    grad = Image.new("RGB", (S, S))
    px = grad.load()
    c0, c1, c2 = EMBER
    for y in range(0, S, 2):
        for x in range(0, S, 2):
            t = (x / S * 0.65 + y / S * 0.35)
            if t < 0.55:
                k = t / 0.55
                col = tuple(int(c0[i] + (c1[i] - c0[i]) * k) for i in range(3))
            else:
                k = (t - 0.55) / 0.45
                col = tuple(int(c1[i] + (c2[i] - c1[i]) * k) for i in range(3))
            for dy in (0, 1):
                for dx in (0, 1):
                    if x + dx < S and y + dy < S:
                        px[x + dx, y + dy] = col

    img.paste(grad, (0, 0), mask)
    return img


def render() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))      # 透明底
    d = ImageDraw.Draw(img)

    for spec, color in COLUMNS:
        d.polygon(points(spec), fill=color + (255,))

    img = gradient_hex(img, points(CENTER))

    d = ImageDraw.Draw(img)
    d.polygon(points(PLAY_POINTS), fill=PLAY)
    return img


def main() -> None:
    WEB.mkdir(parents=True, exist_ok=True)
    master = render()

    master.resize((256, 256), Image.LANCZOS).save(WEB / "icon-256.png")
    master.resize((512, 512), Image.LANCZOS).save(WEB / "icon-512.png")

    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(WEB / "icon.ico", format="ICO", sizes=sizes)
    print("wrote:", ", ".join(str(p.name) for p in sorted(WEB.glob("icon*"))))


if __name__ == "__main__":
    main()
