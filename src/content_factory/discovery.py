"""Trend discovery using free public RSS feeds (Google Trends, Google News, public news).

Zero paid scraping APIs. Never invents trends — every candidate keeps original URLs and dates.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from content_factory.config import DiscoveryConfig, FeedConfig
from content_factory.models import SourceEvidence, TopicCandidate

SENSITIVITY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "death_or_tragedy": ("dead", "death", "deaths", "killed", "fatal", "murder", "suicide", "crash kills", "casualties"),
    "communal_or_political_conflict": ("riot", "riots", "communal", "clash", "violent protest", "terror attack", "bombing", "war crimes"),
    "medical_advice": ("cure", "miracle drug", "stop taking", "dosage", "vaccine causes", "cancer cure", "diagnose"),
    "financial_advice": ("guaranteed return", "buy now stock", "crypto pump", "get rich", "double your money", "financial advice"),
}

HIGH_INTEREST_PATTERNS = re.compile(
    r"\b(how|why|new|record|first|breakthrough|ai|space|nasa|isro|launch|reveal|mystery|secret|india|world|future|ban|update)\b",
    re.IGNORECASE,
)

INDIA_FOCUS_PATTERNS = re.compile(
    r"\b(india|indian|bharat|isro|upi|rbi|sebi|sensex|nifty|rupee|delhi|mumbai|bengaluru|bangalore|chennai|kolkata|hyderabad|pune|ipl|bcci|virat|rohit|cricket|railways|vande bharat|aadhaar|digilocker|maharashtra|gujarat|kerala|tamil nadu|karnataka|up|bihar)\b",
    re.IGNORECASE,
)


def _strip_html(text: str) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    cleaned = re.sub(r"<[^>]+>", " ", unescaped)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def _normalize_title_key(title: str) -> str:
    cleaned = re.sub(r"\s*-\s*[A-Za-z0-9 .&]+$", "", title.strip())  # strip trailing "- Publisher"
    words = re.findall(r"[a-z0-9\u0900-\u097f]+", cleaned.lower())
    stop = {"the", "a", "an", "in", "on", "of", "for", "to", "and", "is", "are", "with", "at", "by", "from"}
    core = [w for w in words if w not in stop][:7]
    return " ".join(core)


def _topic_id(title_key: str) -> str:
    return hashlib.sha1(title_key.encode("utf-8")).hexdigest()[:12]


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _child_text(elem: ET.Element, *names: str) -> str:
    wanted = set(names)
    for child in elem:
        if _local_tag(child.tag) in wanted and child.text:
            return child.text.strip()
    return ""


def _parse_approx_traffic(raw: str) -> float:
    """Convert Google Trends traffic strings like '200K+' or '50,000+' into a 0..1 popularity score."""
    if not raw:
        return 0.0
    digits = re.sub(r"[^0-9.]", "", raw)
    if not digits:
        return 0.0
    num = float(digits)
    if "M" in raw.upper():
        num *= 1_000_000
    elif "K" in raw.upper():
        num *= 1_000
    # Log-scale between 1K and 1M+
    return min(1.0, max(0.0, (math.log10(max(num, 1.0)) - 2.0) / 4.0))


def detect_sensitivity_flags(text: str) -> list[str]:
    lowered = text.lower()
    flags: list[str] = []
    for flag, keywords in SENSITIVITY_KEYWORDS.items():
        # Whole words only (plus simple endings), so "secures" is not "cure" and "deadline" is not "dead"
        if any(re.search(rf"\b{re.escape(kw)}(?:s|es|d|ed)?\b", lowered) for kw in keywords):
            flags.append(flag)
    return flags


def parse_rss_xml(xml_bytes: bytes, feed: FeedConfig, max_items: int = 15) -> list[tuple[SourceEvidence, str | None]]:
    """Parse RSS 2.0 / Atom / Google Trends RSS XML into (SourceEvidence, approx_traffic) tuples."""
    root = ET.fromstring(xml_bytes)
    results: list[tuple[SourceEvidence, str | None]] = []

    items = [el for el in root.iter() if _local_tag(el.tag) in ("item", "entry")]
    for item in items[:max_items]:
        title = _strip_html(_child_text(item, "title"))
        link = _child_text(item, "link")
        if not link:
            for child in item:
                if _local_tag(child.tag) == "link" and child.attrib.get("href"):
                    link = child.attrib["href"].strip()
                    break

        pub_raw = _child_text(item, "pubDate", "published", "updated")
        desc = _strip_html(_child_text(item, "description", "summary", "content"))
        approx_traffic = _child_text(item, "approx_traffic") or None

        # Google Trends RSS sometimes includes nested news_item_url / news_item_title
        if not link or feed.kind == "google_trends":
            for child in item.iter():
                tag = _local_tag(child.tag)
                if tag == "news_item_url" and child.text and child.text.strip():
                    link = child.text.strip()
                    break

        if not title or not link:
            continue

        # Clean trailing source suffix from Google News titles if present
        source_name = feed.name
        for child in item:
            if _local_tag(child.tag) == "source" and child.text:
                source_name = child.text.strip()
                break

        dt = _parse_date(pub_raw)
        iso_date = dt.isoformat() if dt else (pub_raw or None)

        results.append(
            (
                SourceEvidence(
                    title=title,
                    url=link,
                    source_name=source_name,
                    published_at=iso_date,
                    reliability=feed.reliability,
                    snippet=desc[:400],
                ),
                approx_traffic,
            )
        )
    return results


def fetch_feed(feed: FeedConfig, timeout_sec: int, user_agent: str, max_items: int) -> list[tuple[SourceEvidence, str | None]]:
    req = urllib.request.Request(feed.url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        data = resp.read()
    return parse_rss_xml(data, feed, max_items=max_items)


def _freshness_score(published_at: str | None, now: datetime) -> float:
    dt = _parse_date(published_at)
    if not dt:
        return 0.35
    age_hours = max(0.0, (now - dt).total_seconds() / 3600.0)
    # 1.0 within 1 hour, decays smoothly over 72 hours
    return round(math.exp(-age_hours / 30.0), 4)


def rank_topics(
    raw_entries: list[tuple[SourceEvidence, str, str | None]],
    niche: str = "general",
    now: datetime | None = None,
) -> list[TopicCandidate]:
    """Group duplicate/similar stories across sources and rank them.

    Each entry is (SourceEvidence, category, approx_traffic).
    Weights:
      - Freshness: 0.25
      - Popularity (traffic + cross-source count): 0.25
      - Relevance (niche match): 0.20
      - Audience interest (hook/curiosity signals): 0.15
      - Source reliability: 0.15
    """
    ref_now = now or datetime.now(timezone.utc)
    grouped: dict[str, TopicCandidate] = {}

    for ev, category, traffic in raw_entries:
        key = _normalize_title_key(ev.title)
        if not key:
            continue
        tid = _topic_id(key)
        existing = grouped.get(tid)
        if existing is None:
            clean_title = re.sub(r"\s*-\s*[^-]{2,40}$", "", ev.title).strip() if " - " in ev.title else ev.title
            grouped[tid] = TopicCandidate(
                id=tid,
                title=clean_title or ev.title,
                category=category,
                summary=ev.snippet,
                sources=[ev],
                published_at=ev.published_at,
                approx_traffic=traffic,
            )
        else:
            if all(s.url != ev.url for s in existing.sources):
                existing.sources.append(ev)
            if not existing.summary and ev.snippet:
                existing.summary = ev.snippet
            if traffic and not existing.approx_traffic:
                existing.approx_traffic = traffic

    ranked: list[TopicCandidate] = []
    niche_lower = niche.lower().strip()
    for cand in grouped.values():
        freshness = max(_freshness_score(s.published_at, ref_now) for s in cand.sources)
        traffic_score = _parse_approx_traffic(cand.approx_traffic or "")
        multi_source_score = min(1.0, (len({s.source_name for s in cand.sources}) - 1) * 0.35)
        popularity = round(min(1.0, max(traffic_score, multi_source_score + 0.25)), 4)

        if niche_lower in ("general", "all", ""):
            relevance = 0.85
        elif niche_lower == "india":
            text_blob = f"{cand.title} {cand.summary} {' '.join(s.source_name for s in cand.sources)}"
            if INDIA_FOCUS_PATTERNS.search(text_blob):
                relevance = 1.0
            elif any(" IN" in s.source_name or "Hindu" in s.source_name for s in cand.sources):
                relevance = 0.72
            else:
                relevance = 0.25
        elif cand.category.lower() == niche_lower or niche_lower in cand.title.lower() or niche_lower in cand.summary.lower():
            relevance = 1.0
        else:
            relevance = 0.40

        interest_hits = len(HIGH_INTEREST_PATTERNS.findall(f"{cand.title} {cand.summary}"))
        audience_interest = round(min(1.0, 0.35 + interest_hits * 0.16), 4)
        reliability = round(sum(s.reliability for s in cand.sources) / len(cand.sources), 4)

        # Down-rank bare search-query strings like "... match scorecard" from Google Trends
        if "scorecard" in cand.title.lower() or "live score" in cand.title.lower():
            audience_interest = round(audience_interest * 0.35, 4)

        total = (
            freshness * 0.25
            + popularity * 0.25
            + relevance * 0.20
            + audience_interest * 0.15
            + reliability * 0.15
        )
        flags = detect_sensitivity_flags(f"{cand.title} {cand.summary}")

        cand.freshness_score = freshness
        cand.popularity_score = popularity
        cand.relevance_score = round(relevance, 4)
        cand.audience_interest_score = audience_interest
        cand.reliability_score = reliability
        cand.total_score = round(total, 4)
        cand.sensitivity_flags = flags
        cand.needs_manual_review = bool(flags)
        ranked.append(cand)

    ranked.sort(key=lambda c: c.total_score, reverse=True)
    return ranked


def discover_topics(
    cfg: DiscoveryConfig,
    niche: str = "general",
    limit: int = 15,
) -> tuple[list[TopicCandidate], list[str]]:
    """Fetch all configured free RSS feeds and return (ranked_topics, feed_errors)."""
    raw_entries: list[tuple[SourceEvidence, str, str | None]] = []
    errors: list[str] = []

    for feed in cfg.feeds:
        try:
            parsed = fetch_feed(
                feed,
                timeout_sec=cfg.request_timeout_sec,
                user_agent=cfg.user_agent,
                max_items=cfg.max_items_per_feed,
            )
            for ev, traffic in parsed:
                raw_entries.append((ev, feed.category, traffic))
        except (urllib.error.URLError, TimeoutError, ET.ParseError, OSError) as exc:
            errors.append(f"{feed.name}: {exc}")

    ranked = rank_topics(raw_entries, niche=niche)
    return ranked[:limit], errors
