from __future__ import annotations

import hashlib
import unittest

from deepseek_pet import qr


class SizeTests(unittest.TestCase):
    def test_version_sizes(self) -> None:
        for version in range(1, 10):
            matrix = qr.matrix_for(b"HELLO", version=version, mask=0)
            self.assertEqual(len(matrix), 17 + 4 * version)
            self.assertTrue(all(len(row) == len(matrix) for row in matrix))

    def test_capacity_limits(self) -> None:
        self.assertEqual(qr.pick_version(b"x" * 14), 1)
        self.assertEqual(qr.pick_version(b"x" * 15), 2)
        with self.assertRaises(ValueError):
            qr.pick_version(b"x" * 400)


class StructureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.matrix = qr.matrix_for(b"https://txz.qq.com/p?k=abc", version=4, mask=3)
        self.size = len(self.matrix)

    def test_finder_patterns(self) -> None:
        for (ox, oy) in ((0, 0), (self.size - 7, 0), (0, self.size - 7)):
            for dy in range(7):
                for dx in range(7):
                    expected = 1 if (dx in (0, 6) or dy in (0, 6)) or (2 <= dx <= 4 and 2 <= dy <= 4) else 0
                    self.assertEqual(self.matrix[oy + dy][ox + dx], expected, (ox, oy, dx, dy))

    def test_timing_patterns(self) -> None:
        for i in range(8, self.size - 8):
            self.assertEqual(self.matrix[6][i], 1 if i % 2 == 0 else 0)
            self.assertEqual(self.matrix[i][6], 1 if i % 2 == 0 else 0)

    def test_dark_module(self) -> None:
        self.assertEqual(self.matrix[self.size - 8][8], 1)

    def test_golden_matrix(self) -> None:
        # 这个指纹来自与 `qrcode` 库逐模块比对通过的实现；改坏了就会变。
        payload = b"https://txz.qq.com/p?k=U8MgX4OlBGfPQ5-tdE*gQkmnjGJ5j9vN&f=1600001604"
        matrix = qr.matrix_for(payload)
        row_major = "".join(str(v) for row in matrix for v in row)
        digest = hashlib.sha256(row_major.encode("ascii")).hexdigest()
        self.assertEqual(digest, GOLDEN_SHA256)
        self.assertEqual(len(matrix), 37)


class ImageTests(unittest.TestCase):
    def test_png_size(self) -> None:
        image = qr.to_png("HELLO", scale=4, border=2)
        self.assertEqual(image.size, ((21 + 4) * 4, (21 + 4) * 4))
        self.assertEqual(image.mode, "L")


GOLDEN_SHA256 = "8a3cf01e37b05791b97bdefae3f4f7c6168510356317d5d3efee8cf64e6b5e1b"
# 由与 `qrcode` 库逐模块比对通过的实现生成（版本 5、掩码 2）。


if __name__ == "__main__":
    unittest.main()
