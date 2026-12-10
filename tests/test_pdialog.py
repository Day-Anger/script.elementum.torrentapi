# tests/test_pdialog.py
"""The progress dialog must call Kodi with the current signature.

`DialogProgressBG.update(percent, heading, message)` — three arguments. The v19
removal of `line1/line2/line3` covers `Dialog` and the modal `DialogProgress`, not
the background dialog, so a two-argument call here is a TypeError at runtime on any
Kodi from 19 up. The heading is the dialog id, so every update must pass the same
heading that was used at create.

Run with: py -3 tests/run_all.py
"""

import unittest

import helpers
import xbmcgui

import pdialoghelper


class PDialogTest(helpers.AddonTestCase):
    def test_create_uses_the_current_signature(self):
        pdialoghelper.PDialog("Searching")
        self.assertEqual(
            xbmcgui.progress_events,
            [("create", pdialoghelper.DEFAULT_HEADING, "Searching")],
        )

    def test_update_repasses_the_same_heading(self):
        dialog = pdialoghelper.PDialog("Searching")
        dialog.update(50, "Filtering")
        dialog.update(100)
        self.assertEqual(
            xbmcgui.progress_events[1:],
            [
                ("update", 50, pdialoghelper.DEFAULT_HEADING, "Filtering"),
                ("update", 100, pdialoghelper.DEFAULT_HEADING, ""),
            ],
        )

    def test_close_is_called(self):
        dialog = pdialoghelper.PDialog("Searching")
        dialog.close()
        self.assertEqual(xbmcgui.progress_events[-1], ("close",))


if __name__ == "__main__":
    unittest.main()
