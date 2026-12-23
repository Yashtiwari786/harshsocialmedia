from datetime import datetime, timezone

from content_factory.config import FeedConfig
from content_factory.discovery import detect_sensitivity_flags, parse_rss_xml, rank_topics

SAMPLE_RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:ht="https://trends.google.com/trending/rss">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>ISRO announces new lunar mission breakthrough - BBC</title>
      <link>https://example.com/isro-lunar</link>
      <pubDate>Tue, 22 Dec 2026 07:00:00 GMT</pubDate>
      <description>&lt;p&gt;India reveals major space milestone.&lt;/p&gt;</description>
      <ht:approx_traffic>200K+</ht:approx_traffic>
      <source>BBC</source>
    </item>
    <item>
      <title>Local riot clash reported overnight</title>
      <link>https://example.com/riot</link>
      <pubDate>Tue, 22 Dec 2026 06:00:00 GMT</pubDate>
      <description>Violence reported during protest.</description>
    </item>
  </channel>
</rss>"""


def test_parse_rss_and_rank():
    feed = FeedConfig(name="Test RSS", url="https://example.com/rss", category="science", reliability=0.95)
    parsed = parse_rss_xml(SAMPLE_RSS, feed, max_items=10)
    assert len(parsed) == 2
    ev1, traffic1 = parsed[0]
    assert ev1.source_name == "BBC"
    assert ev1.url == "https://example.com/isro-lunar"
    assert "<p>" not in ev1.snippet
    assert traffic1 == "200K+"

    now = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
    ranked = rank_topics(
        [(ev, feed.category, traffic) for ev, traffic in parsed],
        niche="science",
        now=now,
    )
    assert len(ranked) == 2
    assert ranked[0].total_score >= ranked[1].total_score
    assert ranked[0].sources[0].url == "https://example.com/isro-lunar"
    assert not ranked[0].needs_manual_review

    riot_topic = next(t for t in ranked if "riot" in t.title.lower())
    assert riot_topic.needs_manual_review is True
    assert "communal_or_political_conflict" in riot_topic.sensitivity_flags


def test_detect_sensitivity_flags():
    assert "medical_advice" in detect_sensitivity_flags("Miracle drug cancer cure discovered")
    assert "financial_advice" in detect_sensitivity_flags("Guaranteed return crypto pump")
    assert "death_or_tragedy" in detect_sensitivity_flags("Fatal crash kills five")
    assert detect_sensitivity_flags("New telescope captures distant galaxy") == []
