import io
import unittest
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from server import (
    apply_supplemental_metadata,
    group_stories,
    make_xlsx,
    merge_stories,
    parse_date,
    parse_feed,
)


class FeedTests(unittest.TestCase):
    def test_config_includes_targeted_batanes_sources(self):
        config = json.loads(Path("sources.json").read_text(encoding="utf-8"))
        names = " ".join(source["name"].lower() for source in config["sources"])
        self.assertIn("batanes", names)
        self.assertIn("comelec", names)
        self.assertIn("namfrel", names)

    def test_config_includes_sunstar_fake_news_article(self):
        config = json.loads(Path("sources.json").read_text(encoding="utf-8"))
        links = [item["link"] for item in config["supplemental_items"]]
        self.assertIn(
            "https://www.sunstar.com.ph/manila/comelec-denies-fake-news-on-november-28-special-bske",
            links,
        )
        article = next(
            item for item in config["supplemental_items"]
            if item["link"].endswith("comelec-denies-fake-news-on-november-28-special-bske")
        )
        self.assertEqual(article["published"], "2026-10-09")

    def test_timezone_less_feed_dates_are_interpreted_as_manila_time(self):
        self.assertEqual(parse_date("2026-11-21T12:50:00"), "2026-11-21T04:50:00+00:00")
        self.assertEqual(parse_date("2026-11-21T12:50:00+00:00"), "2026-11-21T12:50:00+00:00")

    def test_parses_rss_fields_without_article_body(self):
        xml = b"""<rss><channel><item><title>Naga City vote set for Saturday</title>
        <link>https://example.test/story</link><pubDate>Sat, 21 Nov 2026 01:00:00 GMT</pubDate>
        <description><![CDATA[Brief <b>feed</b> snippet]]></description></item></channel></rss>"""
        [story] = parse_feed(xml, "Example")
        self.assertEqual(story["headline"], "Naga City vote set for Saturday")
        self.assertIn("Brief feed snippet", story["snippet"])
        self.assertEqual(story["source"], "Example")
        self.assertTrue(story["link"].startswith("https://"))

    def test_groups_identical_headlines_and_keeps_each_original(self):
        stories = group_stories([
            {"headline": "Naga City vote is set", "published": "2026-11-20T10:00:00+00:00",
             "snippet": "First", "source": "Outlet A", "link": "https://a.test/1"},
            {"headline": "Naga City vote is set", "published": "2026-11-20T11:00:00+00:00",
             "snippet": "Second", "source": "Outlet B", "link": "https://b.test/2"},
        ])
        self.assertEqual(len(stories), 1)
        self.assertEqual({source["source"] for source in stories[0]["sources"]}, {"Outlet A", "Outlet B"})
        self.assertEqual(len(stories[0]["sources"]), 2)

    def test_keeps_distinct_headlines_that_share_a_prefix(self):
        stories = group_stories([
            {"headline": "Naga City - mayor meets voters", "published": "", "snippet": "",
             "source": "Outlet A", "link": "https://a.test/1"},
            {"headline": "Naga City - roads remain closed", "published": "", "snippet": "",
             "source": "Outlet B", "link": "https://b.test/2"},
        ])
        self.assertEqual(len(stories), 2)

    def test_supplemental_metadata_overrides_feed_date(self):
        stories = group_stories([
            {"headline": "Comelec denies fake news", "published": "2026-11-28",
             "snippet": "", "source": "Google News", "link": "https://example.test/story"},
        ])
        [story] = apply_supplemental_metadata(stories, [{
            "headline": "Comelec denies fake news",
            "published": "2026-10-09",
            "snippet": "Corrected",
            "link": "https://example.test/story",
        }])
        self.assertEqual(story["published"], "2026-10-08T16:00:00+00:00")
        self.assertEqual(story["snippet"], "Corrected")

    def test_merge_retains_old_incoming_metadata(self):
        old_story = group_stories([
            {"headline": "Corrected historical report", "published": "2026-10-09",
             "snippet": "Supplement", "source": "SunStar", "link": "https://example.test/supplement"},
        ])
        [merged] = merge_stories(
            [],
            old_story,
            now=datetime(2026, 11, 28, tzinfo=timezone.utc),
        )
        self.assertEqual(merged["published"], "2026-10-09")

    def test_merge_replaces_stale_incoming_metadata(self):
        stale = group_stories([
            {"headline": "Comelec denies fake news", "published": "2026-11-28",
             "snippet": "Stale", "source": "SunStar", "link": "https://example.test/story"},
        ])
        corrected = group_stories([
            {"headline": "Comelec denies fake news", "published": "2026-10-09",
             "snippet": "Correct metadata", "source": "SunStar", "link": "https://example.test/story"},
        ])
        [merged] = merge_stories(
            stale,
            corrected,
            now=datetime(2026, 10, 20, tzinfo=timezone.utc),
        )
        self.assertEqual(merged["published"], "2026-10-09")
        self.assertEqual(merged["snippet"], "Correct metadata")

    def test_merge_retains_recent_stories_that_have_rolled_off_a_feed(self):
        old_story = group_stories([
            {"headline": "Naga now highly urbanized city", "published": "2026-11-21T04:50:00+00:00",
             "snippet": "", "source": "Inquirer", "link": "https://example.test/old"},
        ])
        current_story = group_stories([
            {"headline": "Another Naga City update", "published": "2026-11-22T04:50:00+00:00",
             "snippet": "", "source": "Outlet B", "link": "https://example.test/new"},
        ])
        merged = merge_stories(
            old_story + group_stories([
                {"headline": "Outdated coverage", "published": "2026-08-30T00:00:00+00:00",
                 "snippet": "", "source": "Outlet C", "link": "https://example.test/expired"},
            ]),
            current_story,
            now=datetime(2026, 11, 22, tzinfo=timezone.utc),
        )
        self.assertEqual(
            {story["headline"] for story in merged},
            {"Naga now highly urbanized city", "Another Naga City update"},
        )

    def test_invalid_xml_is_reported_to_caller(self):
        with self.assertRaises(Exception):
            parse_feed(b"<rss><broken>", "Broken")

    def test_rejects_non_web_links(self):
        xml = b"""<rss><channel><item><title>Unsafe link</title>
        <link>javascript:alert(1)</link></item></channel></rss>"""
        [story] = parse_feed(xml, "Example")
        self.assertEqual(story["link"], "")

    def test_excel_export_is_a_valid_workbook_with_escaped_cells(self):
        workbook = make_xlsx([["Headline", "Notes"], ["A <story>", "Team & verified"]])
        with zipfile.ZipFile(io.BytesIO(workbook)) as archive:
            sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("A &lt;story&gt;", sheet)
        self.assertIn("Team &amp; verified", sheet)


if __name__ == "__main__":
    unittest.main()
