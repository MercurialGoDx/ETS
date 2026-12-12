"""Иконки мобильного HUD (пауза, инвентарь, реклама) для Assets/Resources/MobileUI.

Рисуются кремовым цветом с тёмной обводкой — под круглую деревянную кнопку
Assets/Texture/UI/new/empty_button.png. Рисуем в 4× и уменьшаем для сглаживания.

    python tools/generate_mobile_icons.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 128
SCALE = 4
CREAM = (246, 234, 208, 255)
OUTLINE = (24, 18, 14, 255)
OUT_DIR = Path(__file__).resolve().parent.parent / "Assets" / "Resources" / "MobileUI"


def render(draw_shapes, name):
    big = SIZE * SCALE
    fill = Image.new("L", (big, big), 0)
    draw_shapes(ImageDraw.Draw(fill), big)

    # Обводка — расширенная маска под основной формой, плюс мягкая тень вниз.
    outline = fill.filter(ImageFilter.MaxFilter(4 * SCALE + 1))
    shadow = outline.filter(ImageFilter.GaussianBlur(3 * SCALE))

    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    image.paste((0, 0, 0, 110), (0, 3 * SCALE), shadow)
    image.paste(OUTLINE, (0, 0), outline)
    image.paste(CREAM, (0, 0), fill)
    image.resize((SIZE, SIZE), Image.Resampling.LANCZOS).save(OUT_DIR / f"{name}.png")


def pause(d, s):
    w, h, gap = s * 0.15, s * 0.48, s * 0.09
    top = (s - h) / 2
    for x in (s / 2 - gap - w, s / 2 + gap):
        d.rounded_rectangle([x, top, x + w, top + h], radius=s * 0.04, fill=255)


def bag(d, s):
    # Сумка: корпус, клапан и ручка.
    body = [s * 0.22, s * 0.36, s * 0.78, s * 0.80]
    d.rounded_rectangle(body, radius=s * 0.10, fill=255)
    d.arc([s * 0.36, s * 0.16, s * 0.64, s * 0.48], 180, 360, fill=255, width=int(s * 0.07))
    d.rounded_rectangle([s * 0.22, s * 0.36, s * 0.78, s * 0.52], radius=s * 0.08, fill=0)
    d.rounded_rectangle([s * 0.24, s * 0.38, s * 0.76, s * 0.50], radius=s * 0.07, fill=255)
    d.rounded_rectangle([s * 0.44, s * 0.46, s * 0.56, s * 0.60], radius=s * 0.03, fill=0)


def ad(d, s):
    # Экран с треугольником «смотреть».
    d.rounded_rectangle([s * 0.14, s * 0.22, s * 0.86, s * 0.74], radius=s * 0.09, fill=255)
    d.rounded_rectangle([s * 0.21, s * 0.29, s * 0.79, s * 0.67], radius=s * 0.05, fill=0)
    d.polygon([(s * 0.43, s * 0.36), (s * 0.43, s * 0.60), (s * 0.62, s * 0.48)], fill=255)
    d.rounded_rectangle([s * 0.36, s * 0.78, s * 0.64, s * 0.84], radius=s * 0.03, fill=255)


if __name__ == "__main__":
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    render(pause, "icon_pause")
    render(bag, "icon_bag")
    render(ad, "icon_ad")
    print("written to", OUT_DIR)
