"""Image inspection and photo-derived colours for the native frame renderer."""

from io import BytesIO

from PIL import Image, ImageOps

from .settings import DEFAULT_SCREEN_SHAPE, SCREEN_SIZES, PHOTO_FIT_FULL, PHOTO_FIT_CROP


def image_size(payload: bytes) -> tuple[int, int]:
    """Validate decoding and report displayed dimensions after EXIF rotation."""
    with Image.open(BytesIO(payload)) as image:
        image.load()
        width, height = image.size
        if image.getexif().get(274) in (5, 6, 7, 8):
            return height, width
        return width, height


def background_colour(image: Image.Image) -> tuple[int, int, int]:
    """Sample RGB photo content using ESPFrame's former accent-fill method.

    Reference: jtenniswood/espframe at 47ae12c, espframe_helpers.h,
    fill_accent_color. Keep its grid, saturation weighting and half brightness;
    RGB565 conversion and black-pixel border detection are device-specific and
    unnecessary here because the renderer owns the padding canvas.
    """
    step_x = max(1, image.width // 20)
    step_y = max(1, image.height // 20)
    red = green = blue = total_weight = 0
    pixels = image.load()
    for y in range(step_y // 2, image.height, step_y):
        for x in range(step_x // 2, image.width, step_x):
            r, g, b = pixels[x, y]
            saturation = max(r, g, b) - min(r, g, b)
            weight = saturation * saturation + 1
            red += r * weight
            green += g * weight
            blue += b * weight
            total_weight += weight
    return (
        red // total_weight // 2,
        green // total_weight // 2,
        blue // total_weight // 2,
    )


def tile_sizes(
    canvas_size: tuple[int, int], paired: bool
) -> tuple[tuple[int, int], ...]:
    if not paired:
        return (canvas_size,)
    width, height = canvas_size
    divider = width // 2
    return ((divider, height), (width - divider - 1, height))


def render_tile(payload: bytes, size: tuple[int, int], fit: str) -> Image.Image:
    """Decode once and retain only display-sized pixels after fitting a photo."""
    with Image.open(BytesIO(payload)) as source:
        ImageOps.exif_transpose(source, in_place=True)
        image = source if source.mode == "RGB" else source.convert("RGB")
        if fit == PHOTO_FIT_CROP:
            return ImageOps.fit(image, size, Image.Resampling.LANCZOS)
        contained = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
        if contained.size == size:
            return contained
        result = Image.new("RGB", size, background_colour(image))
        result.paste(
            contained,
            ((size[0] - contained.width) // 2, (size[1] - contained.height) // 2),
        )
        return result


def encode_tiles(
    tiles: list[Image.Image], canvas_size: tuple[int, int]
) -> tuple[bytes, str]:
    if len(tiles) == 1:
        canvas = tiles[0]
        layout = "single"
    else:
        canvas = Image.new("RGB", canvas_size, "black")
        for tile, left in zip(tiles, (0, canvas.width // 2 + 1)):
            canvas.paste(tile, (left, 0))
        layout = "side_by_side"
    output = BytesIO()
    canvas.save(output, "JPEG", quality=95, subsampling=0, optimize=True)
    return output.getvalue(), layout


def render(
    photos: list[dict],
    payloads: list[bytes],
    screen_shape: str = DEFAULT_SCREEN_SHAPE,
    fit: str | None = None,
) -> tuple[bytes, str]:
    canvas_size = SCREEN_SIZES.get(screen_shape, SCREEN_SIZES[DEFAULT_SCREEN_SHAPE])
    sizes = tile_sizes(canvas_size, paired=len(payloads) != 1)
    fit = fit or (PHOTO_FIT_FULL if len(payloads) == 1 else PHOTO_FIT_CROP)
    tiles = [render_tile(payload, size, fit) for payload, size in zip(payloads, sizes)]
    return encode_tiles(tiles, canvas_size)
