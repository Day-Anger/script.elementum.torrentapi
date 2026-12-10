# src/pdialoghelper.py
"""Non-modal background progress dialog.

The signature here is `update(percent, heading, message)`, not the two-argument
form. The v19 removal of `line1/line2/line3` applies to `Dialog` and to the modal
`DialogProgress`; `DialogProgressBG.update` still takes the heading. The heading is
the dialog's id, so every update must pass the same one — that is why it is stored
on the instance instead of being re-derived at each call site.

Non-modal is what makes this usable from the Elementum provider thread: a modal
dialog there is not.
"""
from __future__ import annotations

import xbmcgui

DEFAULT_HEADING = "Elementum [COLOR FF89D644]Torrent API[/COLOR]"


class PDialog:
    def __init__(self, message: str, heading: str = DEFAULT_HEADING) -> None:
        self.pd = xbmcgui.DialogProgressBG()
        self.heading = heading
        self.pd.create(heading, message)

    def update(self, percent: int, message: str = "") -> None:
        self.pd.update(percent, self.heading, message)

    def close(self) -> None:
        self.pd.close()
