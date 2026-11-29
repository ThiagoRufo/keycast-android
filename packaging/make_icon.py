"""Gera o ícone oficial multi-resolução assets/keycast.ico para KeyCast.exe e instalador."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_ICO = ROOT / "assets" / "keycast.ico"


def render_keycast_icon(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Gradiente vertical estilizado (azul profundo -> roxo gamer)
    margin = int(size * 0.04)
    radius = int(size * 0.22)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=radius,
        fill=255,
    )

    grad = Image.new("RGBA", (size, size))
    gdraw = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(29 * (1 - t) + 109 * t)
        g = int(78 * (1 - t) + 40 * t)
        b = int(216 * (1 - t) + 217 * t)
        gdraw.line((0, y, size, y), fill=(r, g, b, 255))

    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)

    # Corpo do teclado minimalista branco
    kb_l = int(size * 0.16)
    kb_t = int(size * 0.34)
    kb_r = int(size * 0.84)
    kb_b = int(size * 0.74)
    draw.rounded_rectangle(
        (kb_l, kb_t, kb_r, kb_b),
        radius=int(size * 0.08),
        fill=(248, 250, 252, 255),
    )

    # Teclas
    key_fill = (30, 41, 59, 255)
    kw = int(size * 0.085)
    kh = int(size * 0.078)
    gap = int(size * 0.032)
    start_x = int(size * 0.22)

    # Fileira 1 (5 teclas)
    y1 = int(size * 0.41)
    for i in range(5):
        x = start_x + i * (kw + gap)
        draw.rounded_rectangle((x, y1, x + kw, y1 + kh), radius=4, fill=key_fill)

    # Fileira 2 (5 teclas)
    y2 = int(size * 0.52)
    for i in range(5):
        x = start_x + i * (kw + gap)
        draw.rounded_rectangle((x, y2, x + kw, y2 + kh), radius=4, fill=key_fill)

    # Barra de espaço
    y3 = int(size * 0.63)
    draw.rounded_rectangle(
        (int(size * 0.30), y3, int(size * 0.70), y3 + int(size * 0.062)),
        radius=4,
        fill=(16, 185, 129, 255),
    )

    # Indicador verde esmeralda (cast/ativo) no canto superior direito
    cx = int(size * 0.78)
    cy = int(size * 0.22)
    outer_r = int(size * 0.125)
    inner_r = int(size * 0.082)
    draw.ellipse(
        (cx - outer_r, cy - outer_r, cx + outer_r, cy + outer_r),
        fill=(15, 23, 42, 255),
    )
    draw.ellipse(
        (cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r),
        fill=(52, 211, 153, 255),
    )

    return img


def main() -> None:
    OUT_ICO.parent.mkdir(parents=True, exist_ok=True)
    base = render_keycast_icon(256)
    base.save(
        OUT_ICO,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated {OUT_ICO} ({OUT_ICO.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
