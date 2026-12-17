"""corpus pdf reencode-jpx: JPEG 2000 images become JPEG, nothing else changes."""
import io

import numpy as np
import pikepdf
import pytest
from PIL import Image, ImageDraw

import pdf_reencode_jpx as rj


def jpx(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "JPEG2000", irreversible=False)
    return buf.getvalue()


def photo(size=(400, 300)) -> Image.Image:
    """A smooth colour gradient with a circle: something JPEG handles well."""
    w, h = size
    x, y = np.meshgrid(np.linspace(0, 255, w), np.linspace(0, 255, h))
    rgb = np.stack([x, y, 255 - x], axis=-1).astype(np.uint8)
    im = Image.fromarray(rgb)
    ImageDraw.Draw(im).ellipse((100, 80, 300, 220), fill=(30, 60, 90))
    return im


def make_pdf(path, image: Image.Image, smask: Image.Image | None = None):
    """One page: the image drawn full-page, and a line of text over it."""
    pdf = pikepdf.new()
    xobj = pikepdf.Stream(pdf, jpx(image))
    xobj.Type, xobj.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
    xobj.Width, xobj.Height = image.size
    xobj.ColorSpace = pikepdf.Name.DeviceRGB if image.mode == "RGB" else pikepdf.Name.DeviceGray
    xobj.BitsPerComponent = 8
    xobj.Filter = pikepdf.Name.JPXDecode
    if smask is not None:
        m = pikepdf.Stream(pdf, jpx(smask))
        m.Type, m.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
        m.Width, m.Height = smask.size
        m.ColorSpace, m.BitsPerComponent = pikepdf.Name.DeviceGray, 8
        m.Filter = pikepdf.Name.JPXDecode
        xobj.SMask = m
    font = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica))
    content = b"q 400 0 0 300 0 0 cm /Im0 Do Q BT /F1 18 Tf 20 20 Td (Holotype MOR 1125) Tj ET"
    page = pikepdf.Dictionary(
        Type=pikepdf.Name.Page, MediaBox=[0, 0, 400, 300],
        Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=xobj),
                                     Font=pikepdf.Dictionary(F1=font)),
        Contents=pdf.make_stream(content))
    pdf.pages.append(pikepdf.Page(page))
    pdf.save(path)


def filters(path):
    with pikepdf.open(path) as pdf:
        return sorted(str(o.get("/Filter")) for o in pdf.objects
                      if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image")


def test_uses_jpx(tmp_path):
    make_pdf(tmp_path / "a.pdf", photo())
    assert rj.uses_jpx(tmp_path / "a.pdf")
    (tmp_path / "empty.pdf").write_bytes(b"")
    assert not rj.uses_jpx(tmp_path / "empty.pdf")


def test_convert_keeps_text_and_appearance(tmp_path):
    src, dst = tmp_path / "a.pdf", tmp_path / "out.pdf"
    make_pdf(src, photo())
    counts = rj.convert(src, dst, quality=80)
    assert counts["converted"]["JPEG"] == 1 and not counts["left"]
    assert filters(dst) == ["/DCTDecode"]
    r = rj.compare(src, dst)
    assert r["text_differs_on"] == []
    assert r["max_mean_diff"] < 2 and r["max_tile_diff"] < 12
    assert rj.verdict({**r, **counts, "bytes_before": 1, "bytes_after": 1}, 5, 12, 90 << 20, 2) is None


def test_soft_mask_becomes_lossless(tmp_path):
    src, dst = tmp_path / "a.pdf", tmp_path / "out.pdf"
    mask = Image.new("L", (400, 300), 0)
    ImageDraw.Draw(mask).rectangle((50, 50, 350, 250), fill=255)
    make_pdf(src, photo(), smask=mask)
    counts = rj.convert(src, dst)
    assert counts["converted"]["JPEG"] == 1 and counts["converted"]["mask, Flate"] == 1
    with pikepdf.open(dst) as pdf:
        m = next(o for o in pdf.objects if isinstance(o, pikepdf.Stream)
                 and str(o.get("/Filter")) == "/FlateDecode" and o.get("/Subtype") == "/Image")
        assert np.array_equal(np.asarray(pikepdf.PdfImage(m).as_pil_image()), np.asarray(mask))


def test_indexed_image_is_left_alone(tmp_path):
    src, dst = tmp_path / "a.pdf", tmp_path / "out.pdf"
    make_pdf(src, photo())
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        img = next(o for o in pdf.objects if isinstance(o, pikepdf.Stream) and o.get("/Subtype") == "/Image")
        img.ColorSpace = pikepdf.Array([pikepdf.Name.Indexed, pikepdf.Name.DeviceRGB, 1, b"\0\0\0\xff\xff\xff"])
        pdf.save(src)
    counts = rj.convert(src, dst)
    assert counts["converted"] == {} and counts["left"] == {"colour space /Indexed": 1}
    assert rj.verdict({**counts, "bytes_before": 1, "bytes_after": 1}, 5, 12, 90 << 20, 2) == "nothing re-encoded"


def test_reduction_spares_a_line_of_text_on_a_blank_page():
    """bartholomai1981a p. 28: a mostly blank page scan passes an average at
    8x with its one line of text destroyed; the square limit refuses it."""
    page = Image.new("L", (1600, 2200), 250)
    ImageDraw.Draw(page).text((200, 1000), "F6140). The specimen " * 3, fill=20, font_size=40)
    assert rj.reduction(page) == 1


def test_reduction_scales_a_smooth_image():
    smooth = photo((1600, 1200)).resize((200, 150), Image.LANCZOS).resize((1600, 1200), Image.BICUBIC)
    assert rj.reduction(smooth) >= 4


def test_masked_image_keeps_its_size(tmp_path):
    """Quartz and PDF.js resample a mask to its image's size, so scaling a
    masked image down blurs the letters the mask draws (owen1842a)."""
    src, dst = tmp_path / "a.pdf", tmp_path / "out.pdf"
    smooth = photo((1600, 1200)).resize((200, 150), Image.LANCZOS).resize((1600, 1200), Image.BICUBIC)
    assert rj.reduction(smooth) >= 4             # unmasked, it would be scaled
    mask = Image.new("L", (1600, 1200), 0)
    ImageDraw.Draw(mask).text((100, 500), "Megalosaurus", fill=255, font_size=120)
    make_pdf(src, smooth, smask=mask)
    counts = rj.convert(src, dst)
    assert counts["converted"]["masked, full size"] == 1
    assert not any(k.startswith("scaled") for k in counts["converted"])
    with pikepdf.open(dst) as pdf:
        img = next(o for o in pdf.objects if isinstance(o, pikepdf.Stream)
                   and str(o.get("/Filter")) == "/DCTDecode")
        assert (int(img.Width), int(img.Height)) == (1600, 1200)


@pytest.mark.parametrize("after, cap, refused", [
    (3_000_000, 2.0, True),
    (3_000_000, None, False),                    # --no-size-cap
    (1_500_000, 2.0, False),
])
def test_growth_cap(after, cap, refused):
    r = {"converted": {"JPEG": 3}, "text_differs_on": [], "max_mean_diff": 1.0,
         "max_tile_diff": 3.0, "bytes_before": 1_000_000, "bytes_after": after}
    assert (rj.verdict(r, 5, 12, 90 << 20, cap) is not None) is refused


def test_soft_limit_applies_without_cap():
    r = {"converted": {"JPEG": 3}, "text_differs_on": [], "max_mean_diff": 1.0,
         "max_tile_diff": 3.0, "bytes_before": 50 << 20, "bytes_after": 95 << 20}
    assert "soft limit" in rj.verdict(r, 5, 12, 90 << 20, None)
