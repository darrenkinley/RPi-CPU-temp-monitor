#!/home/darrenk/.local/share/picframe3/venv/bin/python
"""Show or clear a message on the picture frame.

picframe3 draws /dev/shm/picframe-overlay.png over the photo or video
(viewer.overlay_image in ~/.config/picframe3/config.yaml) within about a
second, and removes it when the file is deleted.

From another Python program (the hyphen in the file name rules out a
plain import, so load it by path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "notify_frame", "/home/darrenk/bin/RPi-CPU-temp-monitor/notify-frame.py")
    notify_frame = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(notify_frame)
    show_alert, clear_alert = notify_frame.show_alert, notify_frame.clear_alert
    show_alert("CPU at 85°C", font_size=100, font_color="red",
               backdrop="dark", position="bottom")
    clear_alert()
"""
import argparse
import os

from PIL import Image, ImageDraw, ImageFont

OVERLAY = "/dev/shm/picframe-overlay.png"
WIDTH, HEIGHT = 1920, 1080          # the frame scales it to the screen
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
EDGE_MARGIN = 100                   # gap between the band and the top/bottom edge
POSITIONS = ("top", "center", "bottom")

COLORS = {
    "red": (230, 0, 0, 255),
    "green": (0, 200, 0, 255),
    "black": (0, 0, 0, 255),
}

# Band drawn behind the text; None means no band.
BACKDROPS = {
    "dark": (0, 0, 0, 170),          # see-through black
    "light": (255, 255, 255, 190),   # see-through white, good for black text
    "solid": (0, 0, 0, 255),         # opaque black
    "white": (255, 255, 255, 255),   # opaque white
    "none": None,
}


def show_alert(text: str, font_size: int = 80, font_color: str = "red",
               backdrop: str = "dark", position: str = "center") -> None:
    img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))   # transparent
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, font_size)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    w, h = right - left, bottom - top
    pad = max(10, font_size // 3)
    band_h = h + 2 * pad
    if position == "top":
        band_top = EDGE_MARGIN
    elif position == "center":
        band_top = (HEIGHT - band_h) // 2
    elif position == "bottom":
        band_top = HEIGHT - EDGE_MARGIN - band_h
    else:
        raise ValueError(f"position must be one of {POSITIONS}")
    band_bottom = band_top + band_h
    x = (WIDTH - w) // 2
    fill = BACKDROPS[backdrop]
    if fill is not None:
        draw.rectangle((x - pad, band_top, x + w + pad, band_bottom), fill=fill)
    draw.text((x - left, band_top + pad - top), text, font=font,
              fill=COLORS[font_color])
    tmp = OVERLAY + ".tmp.png"
    img.save(tmp)
    os.replace(tmp, OVERLAY)     # atomic, so the frame never reads half a file


def clear_alert() -> None:
    try:
        os.remove(OVERLAY)
    except FileNotFoundError:
        pass


def main() -> None:
    p = argparse.ArgumentParser(
        description="Show a message over the picture frame's photo or video, "
                    "or clear it. The message stays up until cleared.",
        epilog='examples:\n'
               '  %(prog)s "CPU at 85°C"\n'
               '  %(prog)s --font-size 120 --font-color black --backdrop light "Hello"\n'
               '  %(prog)s --position top "Backup failed"\n'
               '  %(prog)s --clear',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("text", nargs="?", help="the message to show")
    p.add_argument("--clear", action="store_true",
                   help="remove the message from the screen")
    p.add_argument("--font-size", type=int, default=80, metavar="N",
                   help="text height in pixels on a 1920x1080 screen (default 80)")
    p.add_argument("--font-color", choices=COLORS, default="red",
                   help="text colour (default red)")
    p.add_argument("--backdrop", choices=BACKDROPS, default="dark",
                   help="band behind the text: dark and light are see-through, "
                        "solid and white are opaque, none has no band "
                        "(default dark)")
    p.add_argument("--position", choices=POSITIONS, default="center",
                   help="where on the screen the message goes (default center)")
    a = p.parse_args()

    if a.clear:
        if a.text:
            p.error("give a message or --clear, not both")
        clear_alert()
    elif a.text:
        if not 8 <= a.font_size <= 400:
            p.error("--font-size must be between 8 and 400")
        show_alert(a.text, a.font_size, a.font_color, a.backdrop, a.position)
    else:
        p.error("give a message to show, or --clear")


if __name__ == "__main__":
    main()
