"""Basic image analysis with Pillow: size, colors, brightness, camera info.

Recognising objects in a picture needs a trained vision model, which ShivAI
does not have, so this module only reports what can be measured directly.
"""

import io
import re

from PIL import ExifTags, Image, ImageStat

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "bmp", "webp"}

NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "gray": (128, 128, 128),
    "light gray": (200, 200, 200), "dark gray": (64, 64, 64),
    "red": (220, 30, 30), "dark red": (128, 0, 0), "pink": (255, 160, 190),
    "orange": (255, 140, 0), "brown": (130, 80, 40), "beige": (225, 205, 165),
    "yellow": (250, 220, 40), "olive": (128, 128, 0),
    "green": (40, 170, 60), "dark green": (0, 90, 30), "light green": (150, 230, 140),
    "teal": (0, 128, 128), "cyan": (60, 210, 230),
    "blue": (30, 90, 220), "navy": (0, 0, 110), "sky blue": (135, 195, 240),
    "purple": (130, 50, 170), "violet": (190, 130, 230), "magenta": (230, 40, 200),
}

NO_VISION_NOTE = (
    "_I can measure an image's size, colors and brightness, but I can't "
    "recognise objects or read text in pictures. That needs a trained vision model._"
)


def _color_name(rgb):
    return min(
        NAMED_COLORS,
        key=lambda name: sum((a - b) ** 2 for a, b in zip(rgb, NAMED_COLORS[name])),
    )


class ImageInfo:
    def __init__(self, name, data):
        self.name = name
        image = Image.open(io.BytesIO(data))
        self.format = image.format or "image"
        self.width, self.height = image.size
        self.has_alpha = image.mode in ("RGBA", "LA") or "transparency" in image.info
        self.exif = self._read_exif(image)

        rgb = image.convert("RGB")
        rgb.thumbnail((200, 200))

        self.brightness = sum(ImageStat.Stat(rgb.convert("L")).mean) / 255
        r, g, b = ImageStat.Stat(rgb).mean
        self.grayscale = max(abs(r - g), abs(g - b), abs(r - b)) < 8
        self.colors = self._dominant_colors(rgb)

    @staticmethod
    def _read_exif(image):
        try:
            raw = image.getexif()
        except Exception:
            return {}
        tags = {ExifTags.TAGS.get(k, k): v for k, v in raw.items()}
        wanted = {"Make": "camera maker", "Model": "camera model",
                  "DateTime": "date taken", "Software": "software"}
        return {label: str(tags[key]).strip("\x00 ")
                for key, label in wanted.items() if key in tags}

    @staticmethod
    def _dominant_colors(rgb, count=5):
        quantized = rgb.quantize(colors=8)
        palette = quantized.getpalette()
        total = rgb.width * rgb.height

        shares = {}
        for pixels, index in sorted(quantized.getcolors(), reverse=True):
            name = _color_name(tuple(palette[index * 3:index * 3 + 3]))
            shares[name] = shares.get(name, 0) + pixels / total

        ranked = sorted(shares.items(), key=lambda item: item[1], reverse=True)
        return [(name, share) for name, share in ranked[:count] if share >= 0.03]

    # ----- descriptions --------------------------------------------------

    @property
    def orientation(self):
        if abs(self.width - self.height) < 0.05 * max(self.width, self.height):
            return "square"
        return "landscape" if self.width > self.height else "portrait"

    @property
    def light_level(self):
        if self.brightness > 0.7:
            return "bright"
        if self.brightness < 0.3:
            return "dark"
        return "medium brightness"

    def colors_text(self):
        return ", ".join(f"{name} ({share:.0%})" for name, share in self.colors)

    def describe(self):
        kind = "black-and-white" if self.grayscale else "color"
        lines = [
            f"**{self.name}** is a {self.orientation} {kind} {self.format} image, "
            f"**{self.width} x {self.height}** pixels "
            f"({self.width * self.height / 1e6:.1f} megapixels).",
            f"**Main colors:** {self.colors_text()}",
            f"**Lighting:** {self.light_level} ({self.brightness:.0%} average brightness)"
            + (", with transparent areas" if self.has_alpha else ""),
        ]
        if self.exif:
            lines.append("**Photo details:** " + ", ".join(
                f"{k}: {v}" for k, v in self.exif.items()))
        lines.append(NO_VISION_NOTE)
        return "\n\n".join(lines)

    def answer(self, question):
        q = question.lower()

        if re.search(r"colou?r", q):
            return f"The main colors in **{self.name}** are: {self.colors_text()}."
        if re.search(r"size|dimension|resolution|pixel|how big|width|height", q):
            return (f"**{self.name}** is {self.width} x {self.height} pixels "
                    f"({self.orientation}).")
        if re.search(r"bright|dark|light", q):
            return f"The image is {self.light_level} ({self.brightness:.0%} average brightness)."
        if re.search(r"camera|phone|taken|date|when", q):
            if self.exif:
                return "Photo details: " + ", ".join(f"{k}: {v}" for k, v in self.exif.items())
            return "This image has no camera information saved in it."
        if re.search(r"format|type|extension", q):
            return f"It is a {self.format} file."

        return self.describe()
