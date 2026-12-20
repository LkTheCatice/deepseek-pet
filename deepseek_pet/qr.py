"""Minimal QR Code encoder (byte mode, EC level M, versions 1-9).

Why hand-rolled: the pet ships Pillow only, and NapCat's QQ-login endpoint
answers with a *URL* instead of a picture.  Adding a QR package would mean one
more wheel in the PyInstaller bundle; this file is ~300 lines and testable.

Correctness is checked against the `qrcode` package in tests (same payload,
same version, same mask ⇒ identical module matrix).
"""

from __future__ import annotations

from typing import Iterable

# (version) -> (ec_per_block, [blocks with data codewords...])
# EC level M block layout for versions 1..9.
BLOCKS_M: dict[int, tuple[int, list[int]]] = {
    1: (10, [16]),
    2: (16, [28]),
    3: (26, [44]),
    4: (18, [32, 32]),
    5: (24, [43, 43]),
    6: (16, [27, 27, 27, 27]),
    7: (18, [31, 31, 31, 31]),
    8: (22, [38, 38, 39, 39]),
    9: (22, [36, 36, 36, 37, 37]),
}

ALIGN: dict[int, list[int]] = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46],
}

# GF(256) tables
_EXP = [0] * 512
_LOG = [0] * 256


def _init_gf() -> None:
    value = 1
    for i in range(255):
        _EXP[i] = value
        _LOG[value] = i
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        new = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            new[j] ^= coeff
            new[j + 1] ^= _gf_mul(coeff, _EXP[i])
        poly = new
    return poly


def _rs_ec(data: Iterable[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    remainder = list(data) + [0] * degree
    for i in range(len(data)):
        factor = remainder[i]
        if factor == 0:
            continue
        for j in range(len(gen)):
            remainder[i + j] ^= _gf_mul(gen[j], factor)
    return remainder[len(data):]


def _bch_format(ec_bits: int, mask: int) -> int:
    data = (ec_bits << 3) | mask
    value = data << 10
    for shift in range(14, 9, -1):
        if value & (1 << shift):
            value ^= 0x537 << (shift - 10)
    return ((data << 10) | value) ^ 0x5412


def _bch_version(version: int) -> int:
    value = version << 12
    for shift in range(17, 11, -1):
        if value & (1 << shift):
            value ^= 0x1F25 << (shift - 12)
    return (version << 12) | value


def _data_capacity(version: int) -> int:
    ec_per_block, groups = BLOCKS_M[version]
    total_data = sum(groups)
    # 4 bits mode + 8 bits char count (versions 1-9), then whole bytes.
    return total_data - 2


def pick_version(payload: bytes) -> int:
    for version in range(1, 10):
        if len(payload) <= _data_capacity(version):
            return version
    raise ValueError("内容太长，二维码放不下（最多约 180 字节）")


def _encode_data(payload: bytes, version: int) -> list[int]:
    ec_per_block, groups = BLOCKS_M[version]
    total_data = sum(groups)
    bits: list[int] = []
    bits.extend([0, 1, 0, 0])                  # byte mode
    count = len(payload)
    bits.extend([(count >> i) & 1 for i in range(7, -1, -1)])
    for byte in payload:
        bits.extend([(byte >> i) & 1 for i in range(7, -1, -1)])
    capacity_bits = total_data * 8
    bits.extend([0] * min(4, capacity_bits - len(bits)))
    if len(bits) % 8:
        bits.extend([0] * (8 - len(bits) % 8))
    codewords = [int("".join(str(b) for b in bits[i:i + 8]), 2) for i in range(0, len(bits), 8)]
    pad = [0xEC, 0x11]
    index = 0
    while len(codewords) < total_data:
        codewords.append(pad[index % 2])
        index += 1

    blocks: list[list[int]] = []
    offset = 0
    for size in groups:
        blocks.append(codewords[offset:offset + size])
        offset += size
    ec_blocks = [_rs_ec(block, ec_per_block) for block in blocks]

    out: list[int] = []
    for i in range(max(len(b) for b in blocks)):
        for block in blocks:
            if i < len(block):
                out.append(block[i])
    for i in range(ec_per_block):
        for block in ec_blocks:
            out.append(block[i])
    return out


def _template(version: int) -> tuple[list[list[int | None]], list[list[bool]]]:
    size = 17 + 4 * version
    matrix: list[list[int | None]] = [[None] * size for _ in range(size)]
    reserved: list[list[bool]] = [[False] * size for _ in range(size)]

    def put(x: int, y: int, value: int) -> None:
        if 0 <= x < size and 0 <= y < size:
            matrix[y][x] = value
            reserved[y][x] = True

    def finder(cx: int, cy: int) -> None:
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if not (0 <= x < size and 0 <= y < size):
                    continue
                dist = max(abs(dx), abs(dy))
                put(x, y, 1 if dist not in (2, 4) else 0)

    finder(3, 3)
    finder(size - 4, 3)
    finder(3, size - 4)

    for i in range(size):
        if not reserved[6][i]:
            put(i, 6, 1 if i % 2 == 0 else 0)
        if not reserved[i][6]:
            put(6, i, 1 if i % 2 == 0 else 0)

    centers = ALIGN[version]
    for cy in centers:
        for cx in centers:
            if (cx, cy) in ((6, 6), (6, size - 7), (size - 7, 6)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    dist = max(abs(dx), abs(dy))
                    put(cx + dx, cy + dy, 1 if dist != 1 else 0)

    put(8, size - 8, 1)   # dark module
    # Reserve format areas（注意别把 dark module 那格清掉）.
    for i in range(9):
        for (x, y) in ((i, 8), (8, i)):
            if not reserved[y][x]:
                put(x, y, 0)
    for i in range(8):
        put(size - 1 - i, 8, 0)
        if i != 7:                       # (8, size-8) 是 dark module
            put(8, size - 1 - i, 0)
    put(8, size - 8, 1)

    if version >= 7:
        bits = _bch_version(version)
        for i in range(18):
            bit = (bits >> i) & 1
            put(size - 11 + i % 3, i // 3, bit)
            put(i // 3, size - 11 + i % 3, bit)
    return matrix, reserved


def _place_data(matrix: list[list[int | None]], reserved: list[list[bool]], codewords: list[int]) -> None:
    size = len(matrix)
    bits: list[int] = []
    for cw in codewords:
        bits.extend([(cw >> i) & 1 for i in range(7, -1, -1)])
    index = 0
    upward = True
    x = size - 1
    while x > 0:
        if x == 6:
            x -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for y in rows:
            for dx in (0, -1):
                cx = x + dx
                if reserved[y][cx]:
                    continue
                matrix[y][cx] = bits[index] if index < len(bits) else 0
                index += 1
        upward = not upward
        x -= 2


def _mask(mask_id: int, x: int, y: int) -> bool:
    if mask_id == 0:
        return (x + y) % 2 == 0
    if mask_id == 1:
        return y % 2 == 0
    if mask_id == 2:
        return x % 3 == 0
    if mask_id == 3:
        return (x + y) % 3 == 0
    if mask_id == 4:
        return (y // 2 + x // 3) % 2 == 0
    if mask_id == 5:
        return (x * y) % 2 + (x * y) % 3 == 0
    if mask_id == 6:
        return ((x * y) % 2 + (x * y) % 3) % 2 == 0
    return ((x + y) % 2 + (x * y) % 3) % 2 == 0


def _apply_format(matrix: list[list[int | None]], mask_id: int) -> None:
    size = len(matrix)
    bits = _bch_format(0b00, mask_id)   # EC level M == 00
    for i in range(15):
        bit = (bits >> i) & 1
        # copy 1
        if i < 6:
            matrix[i][8] = bit
        elif i == 6:
            matrix[7][8] = bit
        elif i == 7:
            matrix[8][8] = bit
        elif i == 8:
            matrix[8][7] = bit
        else:
            matrix[8][14 - i] = bit
        # copy 2
        if i < 8:
            matrix[8][size - 1 - i] = bit
        else:
            matrix[size - 15 + i][8] = bit


def _penalty(matrix: list[list[int]]) -> int:
    size = len(matrix)
    score = 0
    for row in matrix:
        run, last = 1, row[0]
        for value in row[1:]:
            if value == last:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run, last = 1, value
        if run >= 5:
            score += 3 + (run - 5)
    for col in range(size):
        run, last = 1, matrix[0][col]
        for row in range(1, size):
            value = matrix[row][col]
            if value == last:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run, last = 1, value
        if run >= 5:
            score += 3 + (run - 5)
    for y in range(size - 1):
        for x in range(size - 1):
            v = matrix[y][x]
            if matrix[y][x + 1] == v and matrix[y + 1][x] == v and matrix[y + 1][x + 1] == v:
                score += 3
    pattern = [1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0]
    for y in range(size):
        for x in range(size - 10):
            if [matrix[y][x + i] for i in range(11)] == pattern:
                score += 40
    for x in range(size):
        for y in range(size - 10):
            if [matrix[y + i][x] for i in range(11)] == pattern:
                score += 40
    dark = sum(sum(row) for row in matrix)
    total = size * size
    ratio = dark * 100 // total
    score += min(abs(ratio - 50) // 5, 10) * 10
    return score


def matrix_for(payload: bytes, version: int | None = None, mask: int | None = None) -> list[list[int]]:
    version = version or pick_version(payload)
    if version not in BLOCKS_M:
        raise ValueError(f"不支持版本 {version}")
    codewords = _encode_data(payload, version)
    base, reserved = _template(version)
    _place_data(base, reserved, codewords)
    best: tuple[int, int, list[list[int]]] | None = None
    masks = [mask] if mask is not None else range(8)
    for mask_id in masks:
        matrix = [[0 if cell is None else cell for cell in row] for row in base]
        for y in range(len(matrix)):
            for x in range(len(matrix)):
                if not reserved[y][x] and _mask(mask_id, x, y):
                    matrix[y][x] ^= 1
        _apply_format(matrix, mask_id)
        if mask is not None:
            return matrix
        score = _penalty(matrix)
        if best is None or score < best[0]:
            best = (score, mask_id, matrix)
    assert best is not None
    return best[2]


def to_png(payload: str | bytes, scale: int = 6, border: int = 4):
    """Return a PIL image (no file written)."""
    from PIL import Image

    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    matrix = matrix_for(data)
    size = len(matrix)
    side = (size + border * 2) * scale
    image = Image.new("L", (side, side), 255)
    pixels = image.load()
    for y, row in enumerate(matrix):
        for x, value in enumerate(row):
            if value:
                x0 = (x + border) * scale
                y0 = (y + border) * scale
                for dy in range(scale):
                    for dx in range(scale):
                        pixels[x0 + dx, y0 + dy] = 0
    return image
