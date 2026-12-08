import io
import zipfile

from django.test import SimpleTestCase

from .imports.images import build_index


class BuildIndexTests(SimpleTestCase):
    def _index(self, names):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name in names:
                zf.writestr(name, b"x")
        return build_index(zipfile.ZipFile(io.BytesIO(buf.getvalue())))

    def test_item_code_ending_in_slash_digit_is_indexed(self):
        index, total = self._index(["IBLTD13100_2.jpg"])
        self.assertEqual(total, 1)
        # Supplier code IBLTD13100/2 normalises to IBLTD131002.
        self.assertIn("ibltd131002", index)
        # It still works as "second photo for IBLTD13100".
        self.assertIn("ibltd13100", index)

    def test_multi_photo_suffix_still_strips(self):
        index, _ = self._index(["698VVC2-2.jpg", "698VVC2.jpg"])
        self.assertIn("698vvc2", index)
        self.assertEqual(len(index["698vvc2"]), 2)


class NamesForKeyTests(SimpleTestCase):
    def test_sibling_exact_code_wins(self):
        from .imports.images import _names_for_key

        all_keys = {"iblm16017", "iblm160171"}
        files = ["IBLM16017.jpg", "IBLM16017_1.jpg"]
        self.assertEqual(
            _names_for_key(files, "iblm16017", all_keys), ["IBLM16017.jpg"]
        )
        self.assertEqual(
            _names_for_key(files, "iblm160171", all_keys), ["IBLM16017_1.jpg"]
        )

    def test_extra_photo_is_kept_when_not_a_code(self):
        from .imports.images import _names_for_key

        all_keys = {"698vvc2"}
        files = ["698VVC2.jpg", "698VVC2-2.jpg"]
        self.assertEqual(len(_names_for_key(files, "698vvc2", all_keys)), 2)
