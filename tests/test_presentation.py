"""验证列表直接返回保存时的静态封面，无需连接数据库。"""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from lowcode_api.presentation import screen_data


class ScreenThumbnailTests(unittest.TestCase):
    def serialize(self, thumbnail, *, full=False):
        now = datetime(2026, 11, 25, tzinfo=timezone.utc)
        screen = SimpleNamespace(
            id="screen-test", name="测试大屏", description="", owner_id="editor",
            schema_version="1.0.0", revision=1, created_at=now, updated_at=now,
            tree={"thumbnail": thumbnail},
        )
        return screen_data(screen, full=full)

    def test_jpeg_is_returned_in_list_without_tree(self):
        thumbnail = "data:image/jpeg;base64,/9j/2Q=="
        result = self.serialize(thumbnail)
        self.assertEqual(result["thumbnail"], thumbnail)
        self.assertNotIn("tree", result)

    def test_existing_svg_cover_remains_supported(self):
        thumbnail = "data:image/svg+xml;base64,PHN2Zy8+"
        self.assertEqual(self.serialize(thumbnail)["thumbnail"], thumbnail)

    def test_thumbnail_size_boundary(self):
        prefix = "data:image/jpeg;base64,"
        thumbnail = prefix + "A" * (350000 - len(prefix))
        self.assertEqual(self.serialize(thumbnail)["thumbnail"], thumbnail)
        self.assertNotIn("thumbnail", self.serialize(thumbnail + "A"))

    def test_external_or_invalid_thumbnail_is_not_returned(self):
        for thumbnail in (None, {}, "https://example.com/cover.jpg", "javascript:alert(1)"):
            with self.subTest(thumbnail=thumbnail):
                self.assertNotIn("thumbnail", self.serialize(thumbnail))

    def test_full_screen_keeps_thumbnail_and_tree(self):
        thumbnail = "data:image/jpeg;base64,/9j/2Q=="
        result = self.serialize(thumbnail, full=True)
        self.assertEqual(result["thumbnail"], thumbnail)
        self.assertEqual(result["tree"]["thumbnail"], thumbnail)


if __name__ == "__main__":
    unittest.main()
