#!/usr/bin/env python3
"""Gera o ícone oficial do Relógio (PNG em várias resoluções + ICO para Windows)."""
from PIL import Image, ImageDraw

BG = (10, 10, 10, 255)
ACCENT = (0, 229, 255, 255)
ACCENT_DIM = (0, 150, 170, 255)
WHITE = (232, 232, 232, 255)


def draw_clock(size):
    """Desenha o ícone do relógio numa resolução dada, com anti-aliasing (supersample 4x)."""
    S = size * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = S * 0.06
    draw.ellipse(
        (margin, margin, S - margin, S - margin),
        fill=BG,
        outline=ACCENT,
        width=max(2, int(S * 0.035)),
    )

    # Marcas das horas (12, 3, 6, 9)
    cx, cy = S / 2, S / 2
    r_outer = S / 2 - margin * 1.6
    r_inner = r_outer - S * 0.05
    import math
    for hour in range(12):
        ang = math.radians(hour * 30 - 90)
        x1 = cx + r_outer * math.cos(ang)
        y1 = cy + r_outer * math.sin(ang)
        x2 = cx + r_inner * math.cos(ang)
        y2 = cy + r_inner * math.sin(ang)
        w = int(S * 0.018) if hour % 3 == 0 else max(1, int(S * 0.008))
        draw.line((x1, y1, x2, y2), fill=WHITE if hour % 3 == 0 else ACCENT_DIM, width=w)

    # Ponteiros (10:08 aprox, visual "relógio de capa")
    hour_ang = math.radians(-60)
    min_ang = math.radians(140)

    hx = cx + r_outer * 0.5 * math.cos(hour_ang)
    hy = cy + r_outer * 0.5 * math.sin(hour_ang)
    draw.line((cx, cy, hx, hy), fill=WHITE, width=int(S * 0.045))

    mx = cx + r_outer * 0.75 * math.cos(min_ang)
    my = cy + r_outer * 0.75 * math.sin(min_ang)
    draw.line((cx, cy, mx, my), fill=ACCENT, width=int(S * 0.03))

    # Centro
    cr = S * 0.035
    draw.ellipse((cx - cr, cy - cr, cx + cr, cy + cr), fill=ACCENT)

    img = img.resize((size, size), Image.LANCZOS)
    return img


if __name__ == "__main__":
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = {s: draw_clock(s) for s in sizes}

    imgs[256].save("icon.png")
    imgs[64].save("icon_64.png")
    imgs[32].save("icon_32.png")

    # ICO multi-resolução para Windows
    imgs[256].save(
        "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("Ícones gerados: icon.png, icon.ico, icon_64.png, icon_32.png")
