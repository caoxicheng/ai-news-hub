from io import BytesIO

import pytest
from PIL import Image

from app.core.errors import BusinessError, Error
from app.services.avatars import MAX_BYTES, encode_avatar


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_reencode(fmt):
    buf = BytesIO()
    exif = Image.Exif()
    exif[270] = "private"
    Image.new("RGB", (320, 150), "blue").save(buf, format=fmt, exif=exif)
    result = encode_avatar(buf.getvalue())
    with Image.open(BytesIO(result)) as avatar:
        assert avatar.format == "WEBP" and avatar.size == (256, 256)
        assert not avatar.getexif()
        assert "private" not in str(avatar.info)


@pytest.mark.parametrize(
    "data,error",
    [
        (b"", Error.AVATAR_INVALID),
        (b"GIF89a", Error.AVATAR_FORMAT),
        (b"\x89PNG\r\n\x1a\ninvalid", Error.AVATAR_INVALID),
        (b"\xff\xd8bad", Error.AVATAR_INVALID),
        (b"RIFFxxxxWEBP", Error.AVATAR_INVALID),
    ],
)
def test_bad_avatar(data, error):
    with pytest.raises(BusinessError) as exc:
        encode_avatar(data)
    assert exc.value.error == error


def test_avatar_limits():
    with pytest.raises(BusinessError) as exc:
        encode_avatar(b"x" * (MAX_BYTES + 1))
    assert exc.value.error == Error.AVATAR_TOO_LARGE
    buf = BytesIO()
    Image.new("1", (4001, 4000)).save(buf, "PNG")
    with pytest.raises(BusinessError) as exc:
        encode_avatar(buf.getvalue())
    assert exc.value.error == Error.AVATAR_INVALID


def test_animated_image():
    buf = BytesIO()
    frames = [Image.new("RGB", (10, 10), color) for color in ("red", "blue")]
    frames[0].save(buf, "WEBP", save_all=True, append_images=frames[1:], duration=100)
    with pytest.raises(BusinessError) as exc:
        encode_avatar(buf.getvalue())
    assert exc.value.error == Error.AVATAR_INVALID
