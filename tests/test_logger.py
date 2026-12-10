# tests/test_logger.py
"""The level gate and the lazy formatting.

Two behaviours are the point:

- in normal mode only warnings and errors reach Kodi; debug and info are dropped
  unless the `debug_logging` setting is on;
- a dropped call does not build the message. The proof is an argument whose
  `__str__` raises: if the call is dropped it is never formatted.

Run with: py -3 tests/run_all.py
"""
import unittest

import helpers
import xbmc
import xbmcaddon

import logger


class Boom:
    def __str__(self):
        raise AssertionError("the message was built while the level was off")


class LevelTest(helpers.AddonTestCase):
    def setUp(self):
        super().setUp()
        self._flag = logger.log.debug_enabled

    def tearDown(self):
        logger.log.debug_enabled = self._flag

    def test_default_level_is_warning(self):
        self.assertFalse(logger.log.debug_enabled,
                         "the setting default must be false")
        logger.log.debug("dropped %s", "x")
        logger.log.info("dropped %s", "y")
        self.assertEqual(xbmc.log_lines, [])
        logger.log.warning("kept %s", "z")
        logger.log.error("kept %s", "w")
        logger.log.fatal("kept %s", "v")
        self.assertEqual([level for level, _ in xbmc.log_lines],
                         [xbmc.LOGWARNING, xbmc.LOGERROR, xbmc.LOGFATAL])

    def test_debug_and_info_pass_when_the_setting_is_on(self):
        logger.log.debug_enabled = True
        logger.log.debug("kept %s", "x")
        logger.log.info("kept %s", "y")
        self.assertEqual([level for level, _ in xbmc.log_lines],
                         [xbmc.LOGDEBUG, xbmc.LOGINFO])

    def test_the_flag_is_read_from_the_setting(self):
        xbmcaddon._set_settings(dict(
            helpers.DEFAULT_SETTINGS,
            **{helpers.PREFIX + "debug_logging": "true"},
        ))
        self.assertTrue(logger.Log("test").debug_enabled)
        xbmcaddon._set_settings(dict(
            helpers.DEFAULT_SETTINGS,
            **{helpers.PREFIX + "debug_logging": "false"},
        ))
        self.assertFalse(logger.Log("test").debug_enabled)

    def test_dropped_call_does_not_format_the_message(self):
        # Boom raises when it is formatted. A dropped call never formats it.
        logger.log.debug("%s", Boom())
        logger.log.info("%s", Boom())
        self.assertEqual(xbmc.log_lines, [])

    def test_format_is_applied_when_the_message_is_emitted(self):
        logger.log.error("kept %s of %d", "a", 3)
        self.assertEqual(
            xbmc.log_lines,
            [(xbmc.LOGERROR, "[script.elementum.torrentapi] kept a of 3")],
        )

    def test_a_percent_without_arguments_is_not_formatted(self):
        logger.log.error("100% done")
        self.assertEqual(xbmc.log_lines,
                         [(xbmc.LOGERROR, "[script.elementum.torrentapi] 100% done")])


if __name__ == "__main__":
    unittest.main()
