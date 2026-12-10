# tests/mock_kodi/xbmcgui.py
"""Mock of the Kodi `xbmcgui` module for standalone unit tests."""

notifications = []
progress_events = []


class Dialog:
    def notification(self, heading, message, icon=None, sound=False, time=0):
        notifications.append((heading, message))

    def ok(self, heading, message):
        notifications.append((heading, message))
        return True


class DialogProgressBG:
    def create(self, heading, message):
        progress_events.append(("create", heading, message))

    def update(self, percent, heading, message):
        progress_events.append(("update", percent, heading, message))

    def close(self):
        progress_events.append(("close",))


def _reset_all():
    notifications.clear()
    progress_events.clear()
