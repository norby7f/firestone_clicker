"""Text recognition with the OCR engine built into Windows 10/11 (Windows.Media.Ocr, via the winrt packages).

Needs an OCR-capable language installed in Windows (English ships with en-US/en-GB installs).
"""
import asyncio
import threading
from dataclasses import dataclass

from PIL import Image
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.storage.streams import DataWriter

_engine: OcrEngine | None = None
_lock = threading.Lock()  # one recognition at a time; the engine is shared


def _get_engine() -> OcrEngine:
    global _engine
    if _engine is None:
        lang = Language("en-US")
        engine = OcrEngine.try_create_from_language(lang) if OcrEngine.is_language_supported(lang) else None
        _engine = engine or OcrEngine.try_create_from_user_profile_languages()
        if _engine is None:
            raise RuntimeError("Windows OCR unavailable (no OCR language installed)")
    return _engine


def _to_bitmap(img: Image.Image) -> SoftwareBitmap:
    r, g, b, a = img.convert("RGBA").split()
    writer = DataWriter()
    writer.write_bytes(Image.merge("RGBA", (b, g, r, a)).tobytes())  # BGRA byte order
    return SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, img.width, img.height)


@dataclass
class Line:
    text: str
    box: tuple[int, int, int, int]  # left, top, right, bottom in image pixels (union of the words)

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.box
        return (l + r) // 2, (t + b) // 2


def read_lines(img: Image.Image) -> list[Line]:
    """Text lines found in the image, in the order the engine reports them (roughly top-to-bottom)."""
    with _lock:
        engine = _get_engine()

        async def run():
            return await engine.recognize_async(_to_bitmap(img))

        result = asyncio.run(run())
    lines = []
    for line in result.lines:
        rects = [w.bounding_rect for w in line.words]
        box = (
            round(min(r.x for r in rects)), round(min(r.y for r in rects)),
            round(max(r.x + r.width for r in rects)), round(max(r.y + r.height for r in rects)),
        )
        lines.append(Line(line.text, box))
    return lines
