"""Local presentation settings, kept separate from manuscript and model requests."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps


@dataclass(frozen=True)
class Palette:
    name: str
    paper: str
    ink: str
    accent: str
    tint: str
    night: str
    glow: str
    highlight: str
    serif: bool = False


THEMES = {
    "atlas": Palette("Atlas", "FFFFFF", "102D42", "006D69", "E5F5F1", "102D42", "87E2C9", "FFB858"),
    "folio": Palette("Folio", "FCF8EF", "361F29", "8F303B", "F1E5D5", "361F29", "F2CB93", "DA9970", True),
    "signal": Palette("Signal", "F5F8FF", "142349", "234CCC", "E4EBFF", "111D40", "A8CDFF", "66E2D0"),
    "grove": Palette("Grove", "FAFBF2", "173C31", "21664D", "E6EFDC", "123C33", "BEE6AE", "F4CF75", True),
}
MODES = ("mixed", "light", "dark")


def options(parser):
    group = parser.add_argument_group("Presentation design")
    group.add_argument("--theme", choices=THEMES, default="atlas")
    group.add_argument("--mode", choices=MODES, default="mixed")
    group.add_argument("--brand", default="", help="Institution or course name")
    group.add_argument("--logo", type=Path, help="Local PNG or JPEG")


@dataclass(frozen=True)
class Design:
    theme: str = "atlas"
    mode: str = "mixed"
    brand: str = ""
    logo: bytes = b""

    def __post_init__(self):
        if self.theme not in THEMES or self.mode not in MODES:
            raise ValueError("Unknown theme or presentation mode")
        if len(self.brand)>40 or (self.brand and not self.brand.isprintable()):
            raise ValueError("Use up to 40 printable characters for branding")

    @property
    def metadata(self):
        return dict(theme=self.theme, mode=self.mode, brand=self.brand,
                    logo_sha256=sha256(self.logo).hexdigest() if self.logo else None,
                    renderer="1.0")

    @classmethod
    def from_args(cls, args):
        return cls(args.theme, args.mode, args.brand.strip(), load_logo(args.logo))


def load_logo(path):
    if not path:
        return b""
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 8*1024**2:
        raise ValueError("Choose a local PNG or JPEG logo up to 8 MiB")
    try:
        with Image.open(path, formats=["PNG","JPEG"]) as im:
            if im.width*im.height > 16_000_000:
                raise ValueError("Logo exceeds 16 megapixels")
            im = ImageOps.exif_transpose(im).convert("RGBA")
            im.thumbnail((480,160), Image.Resampling.LANCZOS)
            buf = BytesIO()
            im.save(buf,"PNG")
            return buf.getvalue()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Cannot read logo. Choose a PNG or JPEG.") from exc
