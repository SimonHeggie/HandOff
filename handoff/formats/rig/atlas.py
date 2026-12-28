"""Pack a rig's pictures into one sheet for targets that need a single texture."""
from __future__ import annotations


def pack(sizes, padding=2, limit=8192):
    """Shelf-pack ``{name: (width, height)}``. Returns (sheet_width, sheet_height, {name: (x, y)})."""
    order = sorted(sizes, key=lambda n: (-sizes[n][1], -sizes[n][0], n))
    area = sum((w + padding) * (h + padding) for w, h in sizes.values())
    widest = max((w for w, _ in sizes.values()), default=1) + 2 * padding
    width = 64
    while width < widest or width * width < area:
        width *= 2
    while True:
        x = y = padding
        shelf = 0
        placed = {}
        for name in order:
            w, h = sizes[name]
            if x + w + padding > width:
                x, y, shelf = padding, y + shelf + padding, 0
            placed[name] = (x, y)
            x += w + padding
            shelf = max(shelf, h)
        height = y + shelf + padding
        if height <= width or width >= limit:
            break
        width *= 2
    if width > limit or height > limit:
        raise ValueError(f'the pictures need a sheet larger than {limit} px')
    return width, height, placed


def nest(masks, padding=2, limit=8192):
    """Fit shapes into each other's gaps. ``masks`` is ``{name: 2D bool array}``, True where the picture is used.

    Returns (sheet_width, sheet_height, {name: (x, y)}), like ``pack``. Used pixels of two pictures stay at
    least ``padding`` apart; their rectangles may overlap. Pictures are never turned or split."""
    import numpy as np
    grow = (padding + 1) // 2
    side = sum(m.shape[0] * m.shape[1] for m in masks.values()) ** 0.5
    cell = max(2, int(-(-side // 320)))                       # coarse grid: keeps the search quick at any sheet size

    def cells(mask):
        m = np.pad(np.asarray(mask, bool), grow)
        for _ in range(grow):
            q = np.pad(m, 1)
            m = q[1:-1, 1:-1] | q[:-2, 1:-1] | q[2:, 1:-1] | q[1:-1, :-2] | q[1:-1, 2:] | q[:-2, :-2] | q[:-2, 2:] | q[2:, :-2] | q[2:, 2:]
        h, w = -(-m.shape[0] // cell), -(-m.shape[1] // cell)
        full = np.zeros((h * cell, w * cell), bool)
        full[:m.shape[0], :m.shape[1]] = m
        return full.reshape(h, cell, w, cell).any((1, 3))

    grid = {n: cells(m) for n, m in masks.items()}
    total = sum(int(g.sum()) for g in grid.values())
    widest = max(g.shape[1] for g in grid.values())
    tallest = max(g.shape[0] for g in grid.values())
    orders = (sorted(grid, key=lambda n: (-int(grid[n].sum()), -grid[n].shape[0], n)),             # largest area first
              sorted(grid, key=lambda n: (-grid[n].shape[0], -grid[n].shape[1], n)))               # tallest first
    best = None
    for order in orders:
        for factor in (1.0, 1.1, 1.2, 1.32, 1.45, 1.6):
            width = max(widest, int(total ** 0.5 * factor) + 1)
            used = np.zeros((max(tallest, 2 * total // width) + tallest, width), np.float32)
            placed = {}
            height = 0
            for n in order:
                g = grid[n]
                gh, gw = g.shape
                while True:
                    # every position at once: how many used cells the shape would land on
                    clash = np.fft.irfft2(np.fft.rfft2(used) * np.conj(np.fft.rfft2(g.astype(np.float32), used.shape)), used.shape)
                    free = clash[:used.shape[0] - gh + 1, :width - gw + 1] < 0.5
                    if free.any():
                        break
                    used = np.vstack((used, np.zeros_like(used)))
                y, x = np.unravel_index(int(np.argmax(free)), free.shape)   # lowest row first, then furthest left
                used[y:y + gh, x:x + gw] += g
                placed[n] = (int(x) * cell + grow, int(y) * cell + grow)
                height = max(height, int(y) + gh)
            cost = (max(width, height) * cell > limit, width * height, abs(width - height))
            if best is None or cost < best[0]:
                best = (cost, width * cell, height * cell, placed)
    _, width, height, placed = best
    width = max(x + masks[n].shape[1] for n, (x, _) in placed.items()) + grow
    height = max(y + masks[n].shape[0] for n, (_, y) in placed.items()) + grow
    if width > limit or height > limit:
        raise ValueError(f'the pictures need a sheet larger than {limit} px')
    return width, height, placed


def shapes(rig, names):
    """``{picture: bool array}``: the pixels each picture needs to itself on a sheet.

    A picture drawn only through meshes needs its visible pixels and the area its triangles cover. A picture
    drawn as a plain image is drawn as its whole rectangle, so nothing may sit inside that rectangle."""
    import numpy as np
    from PIL import Image, ImageDraw
    parts = {}
    for slot in rig.slots:
        for part in slot.parts:
            parts.setdefault(part.picture, []).append(part)
    out = {}
    for n in names:
        picture = rig.pictures[n]
        size = (picture.width, picture.height)
        mine = parts.get(n, [])
        if not mine or any(p.kind != 'mesh' or not p.triangles for p in mine):
            out[n] = np.ones(size[::-1], bool)
            continue
        with Image.open(picture.file) as source:
            cover = source.convert('RGBA').getchannel('A').point(lambda a: 255 if a else 0)
        draw = ImageDraw.Draw(cover)
        for p in mine:
            xy = [(p.uvs[i] * size[0], p.uvs[i + 1] * size[1]) for i in range(0, len(p.uvs), 2)]
            for i in range(0, len(p.triangles), 3):
                draw.polygon([xy[k] for k in p.triangles[i:i + 3]], fill=255, outline=255)
        out[n] = np.asarray(cover) > 0
    return out


def sheet(rig, used=None, padding=None, method=None):
    """One RGBA sheet image holding every used picture. Returns (image, {name: (x, y, width, height)}).

    ``method`` 'CONCAVE' fits shapes into each other's gaps; 'RECTANGLES' keeps every rectangle clear.
    Both default to what the rig carries (``rig.atlas_packing``, ``rig.atlas_padding``)."""
    from PIL import Image
    padding = int(getattr(rig, 'atlas_padding', 2) if padding is None else padding)
    method = method or getattr(rig, 'atlas_packing', 'CONCAVE')
    names = sorted(used if used is not None else rig.pictures)
    for n in names:
        if rig.pictures[n].file is None:
            raise ValueError(f'picture {n!r} has no file to pack')
    sizes = {n: (rig.pictures[n].width, rig.pictures[n].height) for n in names}
    packed = None
    if method == 'CONCAVE' and names:
        try:
            import numpy  # noqa: F401
        except ImportError:
            pass
        else:
            packed = nest(shapes(rig, names), padding)
    width, height, placed = packed or pack(sizes, padding)
    image = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    boxes = {}
    for n in names:
        with Image.open(rig.pictures[n].file) as picture:
            picture = picture.convert('RGBA')
            image.alpha_composite(picture, placed[n]) if packed else image.paste(picture, placed[n])
        boxes[n] = (*placed[n], rig.pictures[n].width, rig.pictures[n].height)
    return image, boxes
