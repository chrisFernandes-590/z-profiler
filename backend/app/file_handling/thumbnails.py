import math
from contextlib import closing
from io import BytesIO
from threading import Lock

PDFIUM_LOCK = Lock()
_THUMBNAIL_SIDE = 384
_IMAGE_PIXEL_LIMIT = 16_000_000


def make_thumbnail(filename: str, content_type: str, data: bytes) -> bytes | None:
    import pypdfium2 as pdfium
    from PIL import Image, ImageOps

    with BytesIO() as output:
        try:
            if filename.lower().endswith(".pdf") or content_type == "application/pdf":
                with PDFIUM_LOCK, closing(pdfium.PdfDocument(data)) as document:
                    if not len(document):
                        return None
                    with closing(document[0]) as page:
                        side = max(page.get_size())
                        if not math.isfinite(side) or side <= 0:
                            return None
                        with closing(page.render(scale=_THUMBNAIL_SIDE / side, draw_annots=False)) as bitmap:
                            with bitmap.to_pil() as picture:
                                picture.save(output, format="PNG")
            else:
                with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP", "GIF")) as picture:
                    if picture.width * picture.height > _IMAGE_PIXEL_LIMIT:
                        return None
                    ImageOps.exif_transpose(picture, in_place=True)
                    picture.thumbnail((_THUMBNAIL_SIDE, _THUMBNAIL_SIDE))
                    with picture.convert("RGBA") as clean:
                        clean.info.clear()
                        clean.save(output, format="PNG")
        except (pdfium.PdfiumError, Image.DecompressionBombError, OSError, SyntaxError, ValueError):
            return None
        return output.getvalue()
