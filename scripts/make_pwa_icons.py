"""Render the Sonara open-book sound wave for the installed app and browser."""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "static" / "icons"


def render(size, maskable=False):
    image = Image.new("RGBA", (1600, 1600))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 1599, 1599), radius=0 if maskable else 378, fill="#103539")
    scale = 32 if maskable else 40

    def point(x, y):
        return (int(800 + (x - 20) * scale), int(800 + (y - 20) * scale))

    # A rising sun above the valley between the pages.
    draw.ellipse((*point(16, 6), *point(24, 14)), fill="#ffcc7e")
    for side in (-1, 1):
        for offset, top, base in [(2.5, 18, 32), (7.5, 14, 29.5), (12.5, 10, 28)]:
            x = 20 + offset * side
            draw.rounded_rectangle((*point(x-1.9, top), *point(x+1.9, base)), radius=2*scale,
                                   fill="#9cebd4" if side < 0 else "#fff5df")
    return image.resize((size, size), Image.Resampling.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for label, size in [("favicon-32", 32), ("apple-touch-icon", 180),
                        ("icon-192", 192), ("icon-512", 512),
                        ("icon-maskable-192", 192), ("icon-maskable-512", 512)]:
        render(size, "maskable" in label).save(OUT / (label + ".png"))
