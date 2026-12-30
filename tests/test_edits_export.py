import tempfile
import unittest
from pathlib import Path

from desktop_app.services import effects
from desktop_app.services.export import MediaInfo, Settings, build_command
from tests.test_speed_hdr import clip


class EditTests(unittest.TestCase):
    def test_muted_section_splits_and_survives_undo(self):
        item = clip([4], [1, 1])
        item.muted[:] = [False, True]
        self.assertEqual(item.pieces(), [(0.0, 4, 1), (4, 10, 1, True)])
        state = item.state()
        item.muted[1] = False
        item.restore(state)
        self.assertEqual(item.muted, [False, True])

    def test_filter_order_and_switch_off(self):
        edits = effects.clean_edits({"blur": 3, "grayscale": True,
                                     "filters": [["grayscale", True], ["blur", True]]})
        self.assertEqual(effects.picture(edits, 30), ["hue=s=0", "gblur=sigma=3"])
        edits["filters"] = [["blur", False]]
        self.assertEqual(effects.picture(edits, 30), ["hue=s=0"])
        self.assertEqual(effects.changed({"filters": effects.filter_order([])}), [])


if __name__ == "__main__":
    unittest.main()
