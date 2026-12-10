# tests/test_filters.py
"""Filter behaviour.

The settings names say what they do, so the code must do it. `keywords_block`
excludes and `keywords_require` keeps — the reference addon has these two swapped,
and matches case-sensitively, so a user typing `cam` does not match `Show CAM`.
Nothing else in the code depends on which is which, so only a test on the filter
itself catches it.

Run with: py -3 tests/run_all.py
"""

import unittest

import helpers
import xbmc
import xbmcaddon

import filter
import logger


def item(name, size_bytes=-1, seeds=0):
    return {
        "name": name,
        "_size_bytes": size_bytes,
        "seeds": seeds,
        "_resolution": "720p",
        "release_type": "webdl",
        "info_hash": "a" * 40,
    }


def setting(**values):
    xbmcaddon._set_settings({
        helpers.PREFIX + key: value for key, value in values.items()
    })


class KeywordsTest(helpers.AddonTestCase):
    def test_block_removes_matches(self):
        setting(keywords_block="cam")
        kept = filter.keywords([item("Show CAM"), item("Show 720p")])
        self.assertEqual([result["name"] for result in kept], ["Show 720p"])

    def test_require_keeps_only_matches(self):
        setting(keywords_require="hdr")
        kept = filter.keywords([item("Show HDR"), item("Show 720p")])
        self.assertEqual([result["name"] for result in kept], ["Show HDR"])

    def test_matching_is_case_insensitive(self):
        setting(keywords_block="CAM")
        kept = filter.keywords([item("Show cam"), item("Show 720p")])
        self.assertEqual([result["name"] for result in kept], ["Show 720p"])

    def test_empty_entry_does_not_filter_everything(self):
        """`"" in name` is always true, so an empty setting must be skipped."""
        setting(keywords_block="")
        kept = filter.keywords([item("Show 720p"), item("Show CAM")])
        self.assertEqual(len(kept), 2)


class SizeTest(helpers.AddonTestCase):
    def test_settings_are_gigabytes(self):
        """Labels 32153+ say "Min Size (GB)", so the filter must read GB."""
        setting(size_movie_min="1", size_movie_max="2")
        half_gb = 500 * 1024 * 1024
        inside = 1500 * 1024 * 1024
        kept = filter.size("movie", [item("small", half_gb), item("inside", inside)])
        self.assertEqual([result["name"] for result in kept], ["inside"])

    def test_movie_settings_are_read_not_the_general_ones(self):
        """The settings id is `size_movie_min`; the code must read that id."""
        setting(size_min="0", size_max="100", size_movie_min="1", size_movie_max="2")
        below = 500 * 1024 * 1024
        inside = 1500 * 1024 * 1024
        kept = filter.size(
            "movie", [item("below movie min", below), item("inside", inside)]
        )
        # Reading `size_min`/`size_max` instead would let both through.
        self.assertEqual([result["name"] for result in kept], ["inside"])

    def test_unknown_size_is_kept_only_when_allowed(self):
        setting(size_include_unknown="false", size_movie_min="0", size_movie_max="100")
        kept = filter.size("movie", [item("unknown"), item("small", 1024 * 1024)])
        self.assertEqual([result["name"] for result in kept], ["small"])


class SeedTest(helpers.AddonTestCase):
    def test_zero_seeds_are_excluded(self):
        kept = filter.seed([item("dead", seeds=0), item("alive", seeds=1)])
        self.assertEqual([result["name"] for result in kept], ["alive"])


class SmartFilterTest(helpers.AddonTestCase):
    """`tv_season_episode` decides by year, season and episode.

    These tests pin the behaviour before the function is split up: the filter is
    deliberately loose, so a name that could be the episode must survive, and a name
    that is clearly another season must not.
    """

    def kept(self, names, **kwargs):
        params = {
            "season": 1, "season_name": "", "episode": 3, "global_ep": 3,
            "ep_year": 2007, "season_year": 2007, "start_year": 2007,
        }
        params.update(kwargs)
        results = [item(name) for name in names]
        kept = filter.tv_season_episode(results, **params)
        return [result["name"] for result in kept]

    def test_year_of_another_show_is_dropped(self):
        self.assertEqual(self.kept(["Some Show (2015) S01E03"]), [])

    def test_name_without_a_year_is_dropped(self):
        self.assertEqual(self.kept(["Some Show S01E03"]), [])

    def test_exact_season_and_episode_is_kept(self):
        self.assertEqual(self.kept(["Some Show (2007) S01E03"]),
                         ["Some Show (2007) S01E03"])

    def test_season_range_covering_the_season_is_kept(self):
        self.assertEqual(self.kept(["Some Show (2007) S01-05"]),
                         ["Some Show (2007) S01-05"])

    def test_another_season_is_dropped(self):
        self.assertEqual(self.kept(["Some Show (2007) S02E03"]), [])

    def test_season_one_falls_through_to_the_episode_range(self):
        """Season 1 is the default in release names, so a name marked S01 is not
        rejected outright: the episode range still decides."""
        self.assertEqual(
            self.kept(["Some Show (2007) S01 E01-E05"], season=2),
            ["Some Show (2007) S01 E01-E05"],
        )

    def test_episode_range_covering_the_episode_is_kept(self):
        self.assertEqual(self.kept(["Some Show (2007) E01-E05"]),
                         ["Some Show (2007) E01-E05"])

    def test_episode_of_total_is_kept(self):
        self.assertEqual(self.kept(["Some Show (2007) 3 of 10"]),
                         ["Some Show (2007) 3 of 10"])

    def test_episode_is_not_matched_without_an_absolute_number(self):
        """Elementum gives an absolute number only for a show with several seasons."""
        self.assertEqual(self.kept(["Some Show (2007) E01-E05"], global_ep=0), [])

    def test_season_name_is_kept(self):
        self.assertEqual(self.kept(["Some Show (2007) Special"], season_name="special"),
                         ["Some Show (2007) Special"])

    def test_resolution_is_not_read_as_an_episode_number(self):
        self.assertEqual(self.kept(["Some Show (2007) 1080p"]), [])


class SmartFilterReasonTest(helpers.AddonTestCase):
    """The log has to say why a torrent was dropped, per torrent.

    On a weak device the user cannot profile the filter: kodi.log is the only way to
    see why a show was not matched. "kept 0 of 200" does not answer that, so each
    rejected name has to carry its reason. The cost is about 10 us per rejected name
    when the level is on, and 0.08 us when it is off, so this is worth keeping.

    These lines only appear when the debug flag is on — that is the policy, and the
    test turns the flag on to read them.
    """

    def setUp(self):
        super().setUp()
        logger.log.debug_enabled = True

    def tearDown(self):
        logger.log.debug_enabled = False

    def lines(self, name, **kwargs):
        params = {
            "season": 1, "season_name": "", "episode": 3, "global_ep": 3,
            "ep_year": 2007, "season_year": 2007, "start_year": 2007,
        }
        params.update(kwargs)
        filter.tv_season_episode([item(name)], **params)
        return list(xbmc.log_lines)

    def test_rejected_name_reports_the_reason(self):
        lines = self.lines("Some Show (2015) S01E03")
        reasons = [message for _, message in lines if "kept" not in message]
        self.assertEqual(len(reasons), 1)
        self.assertIn("not suitable year", reasons[0])
        self.assertIn("some show (2015) s01e03", reasons[0])
        self.assertEqual(xbmc.log_lines[0][0], xbmc.LOGDEBUG)

    def test_kept_name_reports_no_reason(self):
        lines = self.lines("Some Show (2007) S01E03")
        self.assertEqual([message for _, message in lines if "kept" not in message], [])
        self.assertTrue(any("kept 1 of 1" in message for _, message in lines))


if __name__ == "__main__":
    unittest.main()
