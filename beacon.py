#!/usr/bin/env python3
"""Beacon: Deterministic SEO/GEO and CRO verification CLI."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

AI_BOTS = ("GPTBot", "OAI-SearchBot", "ClaudeBot", "PerplexityBot", "Google-Extended")

VAGUE_CTAS = {
    "submit",
    "click here",
    "learn more",
    "get started",
    "continue",
    "go",
    "read more",
    "sign up",
    "try now",
}

HYPE_TERMS = (
    "seamless",
    "seamlessly",
    "elevate",
    "unlock",
    "cutting-edge",
    "revolutionary",
    "game-changer",
    "synergy",
    "leverage",
    "delve",
    "best-in-class",
    "world-class",
    "effortlessly",
    "supercharge",
    "next-generation",
    "state-of-the-art",
)

FAKE_URGENCY_PATTERNS = (
    r"\bonly\s+\d+\s+(?:left|remaining|spots?)\b",
    r"\boffer\s+ends\s+(?:in|today|tonight|soon)\b",
    r"\blimited\s+time\s+only\b",
    r"\bact\s+now\b",
    r"\bhurry\b",
    r"\blast\s+chance\b",
    r"\bexpires\s+(?:tonight|today|soon)\b",
    r"\bdon't\s+miss\s+out\b",
)

VANITY_METRIC_PATTERNS = (
    r"\b\d{2,4}x\s+(?:faster|better|roi|growth)\b",
    r"\bmillions\s+of\s+(?:happy\s+)?users\b",
    r"#1\s+(?:in\s+the\s+world|platform|solution)\b",
    r"\bguaranteed\s+(?:results|roi|success)\b",
    r"\binstant\s+roi\b",
)


class _PageParser(HTMLParser):
    """Lightweight stdlib HTML parser collecting SEO and CRO signals."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.title_parts: list[str] = []
        self.in_h1 = False
        self.h1_parts: list[str] = []
        self.h1_list: list[str] = []
        self.in_jsonld = False
        self.jsonld_parts: list[str] = []
        self.jsonld_blocks: list[str] = []
        self.in_script_or_style = False
        self.in_body = False
        self.body_text_parts: list[str] = []
        self.meta_description: str | None = None
        self.meta_robots: list[str] = []
        self.canonicals: list[str] = []
        self.ctas: list[dict[str, Any]] = []
        self._cta_tag: str | None = None
        self._cta_parts: list[str] = []
        self._cta_attrs: dict[str, str] = {}
        self.first_h1_pos: int | None = None
        self.first_cta_pos: int | None = None
        self._char_cursor = 0
        self.headings: list[dict[str, Any]] = []
        self._heading_tag: str | None = None
        self._heading_parts: list[str] = []
        self.table_count = 0
        self.list_count = 0
        self.details_count = 0
        self.paragraphs: list[str] = []
        self._in_p = False
        self._p_parts: list[str] = []
        self.images_missing_alt = 0
        self.has_spa_root = False
        self.has_script_tag = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_l == "body":
            self.in_body = True
        elif tag_l == "title":
            self.in_title = True
        elif tag_l in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._heading_tag = tag_l
            self._heading_parts = []
            if tag_l == "h1":
                self.in_h1 = True
                self.h1_parts = []
                if self.first_h1_pos is None:
                    self.first_h1_pos = self._char_cursor
        elif tag_l == "img":
            if "alt" not in attr_map:
                self.images_missing_alt += 1
        elif tag_l in ("div", "app-root"):
            if tag_l == "app-root" or attr_map.get("id", "") in ("root", "app", "__next", "__nuxt"):
                self.has_spa_root = True
        elif tag_l == "p":
            self._in_p = True
            self._p_parts = []
        elif tag_l == "table":
            self.table_count += 1
        elif tag_l in ("ul", "ol"):
            self.list_count += 1
        elif tag_l == "details":
            self.details_count += 1
        elif tag_l == "meta":
            name = attr_map.get("name", "").strip().lower()
            content = attr_map.get("content", "").strip()
            if name == "description" and self.meta_description is None:
                self.meta_description = content
            elif name == "robots":
                self.meta_robots.append(content)
        elif tag_l == "link":
            rel_tokens = {r.strip().lower() for r in attr_map.get("rel", "").split()}
            if "canonical" in rel_tokens:
                self.canonicals.append(attr_map.get("href", "").strip())
        elif tag_l == "script":
            self.has_script_tag = True
            self.in_script_or_style = True
            if attr_map.get("type", "").strip().lower() == "application/ld+json":
                self.in_jsonld = True
                self.jsonld_parts = []
        elif tag_l == "style":
            self.in_script_or_style = True

        is_button = tag_l == "button"
        is_cta_link = tag_l == "a" and (
            any(tok in attr_map.get("class", "").lower() for tok in ("btn", "button", "cta"))
            or attr_map.get("role", "").lower() == "button"
        )
        is_submit = tag_l == "input" and attr_map.get("type", "").lower() in ("submit", "button")
        if is_submit:
            label = attr_map.get("value", "").strip()
            if self.first_cta_pos is None:
                self.first_cta_pos = self._char_cursor
            self.ctas.append({"tag": "input", "text": label, "pos": self._char_cursor})
        elif (is_button or is_cta_link) and self._cta_tag is None:
            self._cta_tag = tag_l
            self._cta_parts = []
            self._cta_attrs = attr_map

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "body":
            self.in_body = False
        elif tag_l == "title":
            self.in_title = False
        elif tag_l in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = re.sub(r"\s+", " ", "".join(self._heading_parts)).strip()
            if text:
                self.headings.append({"tag": tag_l, "text": text, "pos": self._char_cursor})
            self._heading_tag = None
            self._heading_parts = []
            if tag_l == "h1":
                self.in_h1 = False
                self.h1_list.append(text)
        elif tag_l == "p":
            if self._in_p:
                p_text = re.sub(r"\s+", " ", "".join(self._p_parts)).strip()
                if p_text:
                    self.paragraphs.append(p_text)
                self._in_p = False
                self._p_parts = []
        elif tag_l == "script":
            if self.in_jsonld:
                self.jsonld_blocks.append("".join(self.jsonld_parts).strip())
                self.in_jsonld = False
            self.in_script_or_style = False
        elif tag_l == "style":
            self.in_script_or_style = False

        if self._cta_tag == tag_l:
            text = re.sub(r"\s+", " ", "".join(self._cta_parts)).strip()
            if self.first_cta_pos is None:
                self.first_cta_pos = self._char_cursor
            self.ctas.append({"tag": tag_l, "text": text, "pos": self._char_cursor})
            self._cta_tag = None
            self._cta_parts = []
            self._cta_attrs = {}

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_h1:
            self.h1_parts.append(data)
        if self._heading_tag is not None:
            self._heading_parts.append(data)
        if self._in_p:
            self._p_parts.append(data)
        if self.in_jsonld:
            self.jsonld_parts.append(data)
        if self._cta_tag is not None:
            self._cta_parts.append(data)
        if not self.in_script_or_style:
            if self.in_body or True:
                self.body_text_parts.append(data)
                self._char_cursor += len(data)


def _fetch_text(url: str, timeout: int = 15) -> tuple[int, str]:
    page = _fetch_page(url, timeout=timeout)
    return page["status"], page["body"]


def _fetch_page(url: str, timeout: int = 15) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Beacon-SEO-Audit/1.0",
            "Accept": "text/html,text/plain,application/xhtml+xml;q=0.9,*/*;q=0.8",
        },
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ttfb_ms = round((time.perf_counter() - t0) * 1000, 1)
            charset = resp.headers.get_content_charset() or "utf-8"
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return {"status": resp.status, "body": resp.read().decode(charset, errors="replace"), "headers": headers, "ttfb_ms": ttfb_ms}
    except urllib.error.HTTPError as exc:
        ttfb_ms = round((time.perf_counter() - t0) * 1000, 1)
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return {"status": exc.code, "body": body, "headers": headers, "ttfb_ms": ttfb_ms}


def validate_llms_txt(content: str) -> dict[str, Any]:
    lines = [ln.rstrip() for ln in content.strip().splitlines()]
    has_title = bool(lines and lines[0].startswith("# "))
    has_desc = any(ln.startswith("> ") for ln in lines)
    sections = [ln for ln in lines if ln.startswith("## ")]
    links = re.findall(r"- \[[^\]]+\]\([^)]+\)", content)
    issues: list[str] = []
    if not has_title:
        issues.append("Missing '# Title' header on line 1")
    if not has_desc:
        issues.append("Missing '> Description' blockquote")
    if not sections:
        issues.append("Missing '## Section' headings")
    if not links:
        issues.append("Missing '- [Label](url)' links")
    return {
        "valid": has_title and has_desc and bool(sections) and bool(links),
        "sections": len(sections),
        "links": len(links),
        "issues": issues,
    }


def validate_robots_txt(content: str) -> dict[str, Any]:
    has_user_agent = bool(re.search(r"(?im)^\s*User-agent\s*:", content))
    mentioned_ai_bots = [bot for bot in AI_BOTS if re.search(rf"(?im)\b{re.escape(bot)}\b", content)]
    search_bots = [b for b in ("OAI-SearchBot", "ChatGPT-User", "PerplexityBot") if re.search(rf"(?im)\b{re.escape(b)}\b", content)]
    training_bots = [b for b in ("GPTBot", "Google-Extended", "CCBot") if re.search(rf"(?im)\b{re.escape(b)}\b", content)]
    sitemaps = re.findall(r"(?im)^\s*Sitemap\s*:\s*(\S+)", content)
    blocks_all = bool(
        re.search(r"(?is)User-agent\s*:\s*\*\s*[\r\n]+(?:[^\r\n]*[\r\n]+)*?Disallow\s*:\s*/\s*$", content)
    )
    return {
        "has_user_agent": has_user_agent,
        "mentioned_ai_bots": mentioned_ai_bots,
        "search_bots": search_bots,
        "training_bots": training_bots,
        "sitemaps": sitemaps,
        "blocks_all": blocks_all,
    }


def audit_sitemap(xml_text: str, expected_host: str | None = None) -> dict[str, Any]:
    """Validate sitemap.xml / sitemapindex <loc> URLs for format, duplicates, and same-origin host."""
    locs = [m.strip() for m in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml_text, flags=re.IGNORECASE)]
    seen: set[str] = set()
    duplicates: list[str] = []
    invalid: list[str] = []
    cross_origin: list[str] = []

    for loc in locs:
        parsed = urlparse(loc)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            invalid.append(loc)
        if loc in seen:
            duplicates.append(loc)
        seen.add(loc)
        if expected_host and parsed.netloc and parsed.netloc.lower() != expected_host.lower():
            cross_origin.append(loc)

    ok = bool(locs) and not invalid and not duplicates and not cross_origin
    return {
        "command": "sitemap-audit",
        "ok": ok,
        "url_count": len(locs),
        "unique_count": len(seen),
        "invalid_urls": invalid,
        "duplicate_urls": duplicates,
        "cross_origin_urls": cross_origin,
    }


def audit_seo(
    html: str,
    robots_txt: str | None = None,
    llms_txt: str | None = None,
    response_headers: dict[str, str] | None = None,
    ttfb_ms: float | None = None,
    status_code: int | None = None,
) -> dict[str, Any]:
    parser = _PageParser()
    parser.feed(html)
    parser.close()

    findings: list[dict[str, str]] = []

    def add(level: str, code: str, message: str) -> None:
        findings.append({"level": level, "code": code, "message": message})

    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    if not title:
        add("FAIL", "missing-title", "Missing <title> tag.")
    elif len(title) < 20 or len(title) > 60:
        add("WARN", "title-length", f"Title length is {len(title)} chars (target 30-60).")
    else:
        add("PASS", "title-ok", f"Title present ({len(title)} chars).")

    desc = parser.meta_description
    if desc is None or not desc.strip():
        add("FAIL", "missing-meta-description", "Missing <meta name=\"description\">.")
    elif len(desc.strip()) > 160 or len(desc.strip()) < 70:
        add("WARN", "meta-description-length", f"Meta description is {len(desc.strip())} chars (target 120-160).")
    else:
        add("PASS", "meta-description-ok", f"Meta description present ({len(desc.strip())} chars).")

    if not parser.canonicals:
        add("FAIL", "missing-canonical", "Missing <link rel=\"canonical\">.")
    elif len(parser.canonicals) > 1:
        add("WARN", "multiple-canonicals", f"Found {len(parser.canonicals)} canonical links; expected 1.")
    elif not parser.canonicals[0]:
        add("FAIL", "empty-canonical", "Canonical href is empty.")
    else:
        add("PASS", "canonical-ok", f"Canonical set to {parser.canonicals[0]}.")

    if len(parser.h1_list) == 0:
        add("FAIL", "missing-h1", "No <h1> heading found.")
    elif len(parser.h1_list) > 1:
        add("WARN", "multiple-h1", f"Found {len(parser.h1_list)} <h1> headings; expected 1.")
    else:
        add("PASS", "h1-ok", "Single <h1> present.")

    # Heading order skip (h1 -> h3 etc.)
    levels = [int(h["tag"][1]) for h in parser.headings]
    for a, b in zip(levels, levels[1:]):
        if b > a + 1:
            add("WARN", "heading-order-skip", f"Heading level skipped from h{a} to h{b}.")
            break

    if parser.images_missing_alt > 0:
        add("WARN", "images-missing-alt", f"{parser.images_missing_alt} <img> tag(s) missing alt attribute.")

    noindex = any("noindex" in r.lower() for r in parser.meta_robots)
    plain_words = re.findall(r"\b\w+\b", " ".join(parser.body_text_parts))
    if parser.has_spa_root and parser.has_script_tag and len(plain_words) < 20 and not parser.headings:
        add("FAIL", "javascript-rendering-suspected", "Empty SPA shell detected (<20 words, 0 headings) — SSR/prerender needed for SEO & AI bots.")
    elif not noindex and len(plain_words) < 150:
        add("INFO", "thin-content", f"Indexable page has {len(plain_words)} words (<150).")
    if noindex:
        add("WARN", "meta-noindex", "Page has meta robots noindex directive.")

    if robots_txt is not None:
        r_info = validate_robots_txt(robots_txt)
        if not r_info["has_user_agent"]:
            add("FAIL", "invalid-robots-txt", "robots.txt lacks a User-agent directive.")
        elif r_info["blocks_all"]:
            add("WARN", "robots-blocks-all", "robots.txt disallows '/' for User-agent: *.")
        elif not r_info["mentioned_ai_bots"]:
            add("WARN", "robots-no-ai-policy", "robots.txt does not explicitly mention AI crawlers (GPTBot/ClaudeBot/PerplexityBot).")
        else:
            add("PASS", "robots-ok", f"robots.txt valid; AI bots referenced: {', '.join(r_info['mentioned_ai_bots'])}.")
    else:
        add("WARN", "robots-not-checked", "robots.txt not provided or fetched.")

    if llms_txt is not None:
        l_info = validate_llms_txt(llms_txt)
        if not l_info["valid"]:
            add("FAIL", "invalid-llms-txt", f"llms.txt format issues: {'; '.join(l_info['issues'])}.")
        else:
            add("PASS", "llms-ok", f"llms.txt valid ({l_info['sections']} sections, {l_info['links']} links).")
    else:
        add("WARN", "llms-not-checked", "llms.txt not provided or fetched.")

    schema_types: list[str] = []
    if not parser.jsonld_blocks:
        add("WARN", "missing-jsonld", "No <script type=\"application/ld+json\"> found.")
    else:
        for idx, raw_block in enumerate(parser.jsonld_blocks, start=1):
            try:
                obj = json.loads(raw_block)
            except json.JSONDecodeError as exc:
                add("FAIL", "invalid-jsonld", f"JSON-LD block #{idx} invalid JSON: {exc.msg}.")
                continue
            nodes = obj.get("@graph", [obj]) if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
            for node in nodes:
                if isinstance(node, dict) and "@type" in node:
                    t = node["@type"]
                    schema_types.extend(t if isinstance(t, list) else [str(t)])
            if isinstance(obj, dict) and "@context" not in obj:
                add("WARN", "jsonld-no-context", f"JSON-LD block #{idx} missing @context.")
        if schema_types and not any(f["code"] == "invalid-jsonld" for f in findings):
            add("PASS", "jsonld-ok", f"Valid JSON-LD types: {', '.join(schema_types)}.")

    if response_headers:
        hdrs = {k.lower(): v for k, v in response_headers.items()}
        if "noindex" in hdrs.get("x-robots-tag", "").lower():
            add("WARN", "header-noindex", "HTTP X-Robots-Tag header contains noindex.")
        link_hdr = hdrs.get("link", "")
        canon_m = re.search(r"<([^>]+)>\s*;\s*rel=[\"']?canonical[\"']?", link_hdr, re.IGNORECASE)
        if canon_m and parser.canonicals:
            hdr_canon = canon_m.group(1).strip().rstrip("/")
            html_canon = parser.canonicals[0].strip().rstrip("/")
            if hdr_canon != html_canon:
                add("FAIL", "canonical-conflict", f"HTTP Link canonical '{hdr_canon}' conflicts with HTML canonical '{html_canon}'.")
        if "cf-mitigated" in hdrs:
            add("FAIL", "waf-bot-challenge", "Response blocked by Cloudflare bot challenge (cf-mitigated).")

    if status_code in (403, 503) and re.search(r"just a moment|attention required|cloudflare|captcha", html, re.IGNORECASE):
        add("FAIL", "waf-bot-challenge", f"HTTP {status_code} WAF/bot-challenge interstitial detected.")

    if ttfb_ms is not None and ttfb_ms > 1500:
        add("WARN", "slow-response", f"TTFB {ttfb_ms}ms exceeds 1500ms threshold.")

    fail_count = sum(1 for f in findings if f["level"] == "FAIL")
    warn_count = sum(1 for f in findings if f["level"] == "WARN")
    pass_count = sum(1 for f in findings if f["level"] == "PASS")
    score = max(0, 100 - fail_count * 20 - warn_count * 5)

    return {
        "command": "seo-audit",
        "score": score,
        "facts": {
            "title": title,
            "title_length": len(title),
            "meta_description_length": len(desc.strip()) if desc else 0,
            "canonicals": parser.canonicals,
            "h1_count": len(parser.h1_list),
            "jsonld_types": schema_types,
        },
        "findings": findings,
        "summary": {"fail": fail_count, "warn": warn_count, "pass": pass_count},
    }


def lint_cro(text: str, is_html: bool = True) -> dict[str, Any]:
    findings: list[dict[str, str]] = []

    def add(level: str, code: str, message: str) -> None:
        findings.append({"level": level, "code": code, "message": message})

    if is_html:
        parser = _PageParser()
        parser.feed(text)
        parser.close()
        plain = re.sub(r"\s+", " ", " ".join(parser.body_text_parts)).strip()
        h1_list = parser.h1_list
        ctas = parser.ctas
        total_chars = max(len(plain), 1)
        h1_above_fold = parser.first_h1_pos is not None and parser.first_h1_pos <= max(1800, int(total_chars * 0.4))
        cta_above_fold = parser.first_cta_pos is not None and parser.first_cta_pos <= max(2500, int(total_chars * 0.5))
    else:
        plain = text
        h1_list = [m.group(1).strip() for m in re.finditer(r"(?m)^#\s+(.+)$", text)]
        md_ctas = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text)
        ctas = [{"tag": "a", "text": label.strip(), "pos": text.find(label)} for label, _ in md_ctas]
        lines = text.splitlines()
        first_h1_line = next((i for i, ln in enumerate(lines) if ln.startswith("# ")), None)
        first_cta_line = next((i for i, ln in enumerate(lines) if re.search(r"\[[^\]]+\]\([^)]+\)", ln)), None)
        h1_above_fold = first_h1_line is not None and first_h1_line <= 15
        cta_above_fold = first_cta_line is not None and first_cta_line <= 30

    if not h1_list:
        add("FAIL", "missing-hero-h1", "No primary H1 headline found.")
    else:
        word_count = len(h1_list[0].split())
        if word_count > 14:
            add("WARN", "long-headline", f"Hero H1 has {word_count} words (aim <= 14 for 3-second clarity).")
        if not h1_above_fold:
            add("WARN", "h1-below-fold", "Primary H1 appears late in the document.")
        else:
            add("PASS", "hero-h1-ok", f"Clear above-the-fold H1 ({word_count} words).")

    if not ctas:
        add("FAIL", "missing-cta", "No CTA button or action link found.")
    else:
        vague_found = [c["text"] for c in ctas if c["text"].strip().lower() in VAGUE_CTAS or not c["text"].strip()]
        if vague_found:
            add("FAIL", "vague-cta", f"Vague or empty CTA label(s): {', '.join(repr(v) for v in vague_found)}. Use verb + outcome.")
        else:
            add("PASS", "cta-clarity-ok", f"{len(ctas)} specific CTA(s) found.")
        if not cta_above_fold:
            add("WARN", "cta-below-fold", "Primary CTA appears late; place one above the fold.")

    hype_hits: list[str] = []
    for term in HYPE_TERMS:
        if re.search(rf"(?i)\b{re.escape(term)}\b", plain):
            hype_hits.append(term)
    if hype_hits:
        add("FAIL", "hype-copy", f"Banned hype adjectives/verbs found: {', '.join(hype_hits)}.")
    else:
        add("PASS", "anti-hype-ok", "Zero banned hype adjectives detected.")

    if "\u2014" in plain or "\u2013" in plain:
        add("FAIL", "em-dash", "Contains em-dash/en-dash in copy; replace with period, comma, or colon.")

    placeholder_pat = r"\b(?:" + "TO" + "DO|" + "TB" + "D|" + "FIX" + "ME)\b"
    if re.search(placeholder_pat, plain):
        add("FAIL", "placeholder-copy", "Contains unresolved " + "TO" + "DO/" + "TB" + "D/" + "FIX" + "ME placeholder.")

    fail_count = sum(1 for f in findings if f["level"] == "FAIL")
    warn_count = sum(1 for f in findings if f["level"] == "WARN")
    pass_count = sum(1 for f in findings if f["level"] == "PASS")
    score = max(0, 100 - fail_count * 25 - warn_count * 10)

    return {
        "command": "cro-lint",
        "score": score,
        "facts": {
            "h1_count": len(h1_list),
            "cta_count": len(ctas),
            "hype_hits": hype_hits,
        },
        "findings": findings,
        "summary": {"fail": fail_count, "warn": warn_count, "pass": pass_count},
    }


def _score_entity_graph(jsonld_blocks: list[str]) -> tuple[list[str], int, list[str]]:
    """Evaluate Schema.org JSON-LD entity graph completeness (0-100)."""
    if not jsonld_blocks:
        return [], 0, ["No JSON-LD Schema.org blocks found."]
    schema_types: list[str] = []
    issues: list[str] = []
    points = 0
    for idx, raw_block in enumerate(jsonld_blocks, start=1):
        try:
            obj = json.loads(raw_block)
        except json.JSONDecodeError as exc:
            issues.append(f"JSON-LD block #{idx} invalid JSON: {exc.msg}")
            continue
        if isinstance(obj, dict) and "@context" in obj:
            points += 20
        else:
            issues.append(f"JSON-LD block #{idx} missing @context.")
        nodes = obj.get("@graph", [obj]) if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
        for node in nodes:
            if not isinstance(node, dict) or "@type" not in node:
                continue
            t_val = node["@type"]
            t_list = t_val if isinstance(t_val, list) else [str(t_val)]
            schema_types.extend(t_list)
            if any(k in node for k in ("name", "headline", "mainEntity")):
                points += 30
            if any(k in node for k in ("url", "sameAs", "description", "offers", "author")):
                points += 25
    if len(set(schema_types)) >= 2:
        points += 25
    return list(dict.fromkeys(schema_types)), min(100, points), issues


def audit_geo(
    html: str,
    robots_txt: str | None = None,
    llms_txt: str | None = None,
) -> dict[str, Any]:
    """Audit HTML, llms.txt, robots.txt, and Schema.org for AI Search Optimization (GEO/AEO)."""
    parser = _PageParser()
    parser.feed(html)
    parser.close()

    findings: list[dict[str, str]] = []

    def add(level: str, code: str, message: str) -> None:
        findings.append({"level": level, "code": code, "message": message})

    plain = re.sub(r"\s+", " ", " ".join(parser.body_text_parts)).strip()
    words = plain.split()
    first_60 = " ".join(words[:60])

    # 1. Answer-first lead density
    def_pat = r"\b(?:\w+\s+is\s+(?:a|an|the)\s|\w+\s+refers?\s+to\s|\w+\s+means?\s|\w+\s+defined\s+as\s)"
    has_answer_lead = bool(re.search(def_pat, first_60, re.IGNORECASE)) or bool(
        re.search(r"\d+%|\$[\d,]+|\b\d+\s+(?:minutes?|hours?|days?|users|ms)\b", first_60, re.IGNORECASE)
    )
    if has_answer_lead:
        add("PASS", "answer-first-lead", "Lead 60 words contain a direct definition or concrete fact.")
    else:
        add("FAIL", "weak-answer-lead", "First 60 words lack a direct definition or concrete fact for AI extraction.")

    # Question headings + citable passage blocks
    question_headings = [h for h in parser.headings if h["text"].endswith("?")]
    citable_blocks = [
        p for p in parser.paragraphs
        if 40 <= len(p.split()) <= 250
        and (len(re.findall(r"\b(?:it|they|them|their|this|that|these|those)\b", p, re.IGNORECASE)) / max(len(p.split()), 1)) < 0.06
    ]
    if question_headings or parser.details_count > 0:
        add("PASS", "faq-structure-ok", f"Found {len(question_headings)} question heading(s) and {parser.details_count} FAQ block(s).")
    else:
        add("WARN", "no-faq-headings", "No question-based headings or <details> FAQ blocks found.")

    # 2. Concrete numbers, tables, lists
    pct_hits = len(re.findall(r"\d+(?:\.\d+)?%", plain))
    currency_hits = len(re.findall(r"[$€£][\d,]+(?:\.\d+)?", plain))
    unit_hits = len(re.findall(r"\b\d+(?:,\d{3})*(?:\.\d+)?\s+(?:ms|seconds?|minutes?|hours?|days?|users|customers|fleets?|requests?|x\b)", plain, re.IGNORECASE))
    stat_count = pct_hits + currency_hits + unit_hits
    if stat_count >= 2:
        add("PASS", "stat-density-ok", f"Found {stat_count} concrete numeric/statistical evidence point(s).")
    elif stat_count == 1:
        add("WARN", "low-stat-density", "Only 1 concrete statistic/metric found; add more verifiable numbers.")
    else:
        add("FAIL", "no-concrete-numbers", "Zero concrete numbers, percentages, currencies, or unit metrics found.")

    if parser.table_count > 0 or parser.list_count > 0:
        add("PASS", "structured-elements-ok", f"Found {parser.table_count} table(s) and {parser.list_count} list(s).")
    else:
        add("WARN", "no-tables-or-lists", "No <table> or <ul>/<ol> lists found for structured AI extraction.")

    # 3. Schema.org entity graph + llms.txt + robots.txt
    schema_types, schema_score, schema_issues = _score_entity_graph(parser.jsonld_blocks)
    if schema_score >= 70:
        add("PASS", "entity-graph-ok", f"Schema.org entity graph score {schema_score}/100 ({', '.join(schema_types)}).")
    elif schema_score > 0:
        add("WARN", "entity-graph-partial", f"Schema.org entity graph incomplete ({schema_score}/100): {'; '.join(schema_issues)}")
    else:
        add("FAIL", "missing-entity-graph", "Missing or invalid Schema.org JSON-LD entity graph.")

    if llms_txt is not None:
        l_info = validate_llms_txt(llms_txt)
        if l_info["valid"]:
            add("PASS", "llms-txt-ok", f"llms.txt valid ({l_info['sections']} sections, {l_info['links']} links).")
        else:
            add("FAIL", "invalid-llms-txt", f"llms.txt invalid: {'; '.join(l_info['issues'])}.")
    else:
        add("WARN", "missing-llms-txt", "llms.txt not provided or fetched.")

    if robots_txt is not None:
        r_info = validate_robots_txt(robots_txt)
        if r_info["blocks_all"]:
            add("FAIL", "robots-blocks-ai", "robots.txt blocks all crawlers with Disallow: /.")
        elif r_info["mentioned_ai_bots"]:
            add("PASS", "ai-crawlers-allowed", f"AI bots configured in robots.txt: {', '.join(r_info['mentioned_ai_bots'])}.")
        else:
            add("WARN", "robots-no-ai-bots", "robots.txt does not explicitly reference AI crawlers.")

    # 4. Zero fluff
    hype_hits = [t for t in HYPE_TERMS if re.search(rf"(?i)\b{re.escape(t)}\b", plain)]
    if hype_hits:
        add("FAIL", "fluff-hype", f"Fluff/hype terms reduce citability: {', '.join(hype_hits)}.")
    else:
        add("PASS", "zero-fluff-ok", "Zero banned hype/fluff terms detected.")

    fail_count = sum(1 for f in findings if f["level"] == "FAIL")
    warn_count = sum(1 for f in findings if f["level"] == "WARN")
    pass_count = sum(1 for f in findings if f["level"] == "PASS")
    score = max(0, 100 - fail_count * 20 - warn_count * 8)

    return {
        "command": "geo-audit",
        "score": score,
        "facts": {
            "word_count": len(words),
            "answer_first_lead": has_answer_lead,
            "question_headings": len(question_headings),
            "citable_passages": len(citable_blocks),
            "stat_count": stat_count,
            "table_count": parser.table_count,
            "list_count": parser.list_count,
            "schema_types": schema_types,
            "entity_graph_score": schema_score,
            "hype_hits": hype_hits,
        },
        "findings": findings,
        "summary": {"fail": fail_count, "warn": warn_count, "pass": pass_count},
    }


def lint_pricing(text: str, is_html: bool = True) -> dict[str, Any]:
    """Audit SaaS pricing/landing page for tier anchors, concrete CTAs, and zero dark patterns."""
    findings: list[dict[str, str]] = []

    def add(level: str, code: str, message: str) -> None:
        findings.append({"level": level, "code": code, "message": message})

    if is_html:
        parser = _PageParser()
        parser.feed(text)
        parser.close()
        plain = re.sub(r"\s+", " ", " ".join(parser.body_text_parts)).strip()
        ctas = parser.ctas
    else:
        plain = text
        md_ctas = re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text)
        ctas = [{"tag": "a", "text": label.strip(), "pos": text.find(label)} for label, _ in md_ctas]

    # 1. Clear tier anchor & billing cadence
    price_anchors = re.findall(r"(?:[$€£]\s*\d+(?:,\d{3})*(?:\.\d+)?(?:\s*/\s*(?:mo|month|yr|year|seat|user))?|\bFree\b|\bCustom\s+pricing\b)", plain, re.IGNORECASE)
    tier_names = re.findall(r"\b(?:Free|Starter|Basic|Pro|Growth|Team|Business|Enterprise|Scale)\b", plain, re.IGNORECASE)
    has_cadence = bool(re.search(r"(?i)(?:/mo|/month|/year|per\s+month|per\s+year|monthly|annual|billed\s+(?:monthly|annually))", plain))
    has_recommended_anchor = bool(re.search(r"(?i)\b(?:most\s+popular|recommended|best\s+value)\b", plain))

    if len(price_anchors) >= 2 or (len(price_anchors) >= 1 and len(set(t.lower() for t in tier_names)) >= 2):
        add("PASS", "tier-anchor-ok", f"Detected {len(price_anchors)} price anchor(s) across tiers.")
    elif price_anchors:
        add("WARN", "single-price-anchor", "Only 1 price anchor detected; consider clear tier comparison or anchor.")
    else:
        add("FAIL", "missing-tier-anchor", "No clear pricing tier or price anchor ($/€/£, Free, Custom pricing) found.")

    if not has_cadence:
        add("WARN", "missing-billing-cadence", "Billing cadence (/month, /year, annual) is not clearly stated.")
    if len(set(t.lower() for t in tier_names)) >= 3 and not has_recommended_anchor:
        add("WARN", "no-recommended-tier", "3+ tiers found without a 'Most Popular' or 'Recommended' visual anchor.")

    # 2. Concrete CTA verb
    if not ctas:
        add("FAIL", "missing-pricing-cta", "No CTA buttons or action links found on pricing page.")
    else:
        vague = [c["text"] for c in ctas if c["text"].strip().lower() in VAGUE_CTAS or not c["text"].strip()]
        if vague:
            add("FAIL", "vague-pricing-cta", f"Vague pricing CTA(s): {', '.join(repr(v) for v in vague)}. Use concrete verb + outcome.")
        else:
            add("PASS", "pricing-cta-ok", f"{len(ctas)} concrete pricing CTA(s) found.")

    # 3. Zero fake urgency / vanity metrics / hype / placeholders
    urgency_hits = [pat for pat in FAKE_URGENCY_PATTERNS if re.search(pat, plain, re.IGNORECASE)]
    if urgency_hits:
        add("FAIL", "fake-urgency", f"Detected {len(urgency_hits)} fake urgency / countdown dark pattern(s).")
    else:
        add("PASS", "zero-fake-urgency", "Zero fake urgency patterns detected.")

    vanity_hits = [pat for pat in VANITY_METRIC_PATTERNS if re.search(pat, plain, re.IGNORECASE)]
    if vanity_hits:
        add("FAIL", "vanity-metrics", f"Detected {len(vanity_hits)} unsubstantiated vanity metric claim(s).")
    else:
        add("PASS", "zero-vanity-metrics", "Zero vanity metrics detected.")

    hype_hits = [t for t in HYPE_TERMS if re.search(rf"(?i)\b{re.escape(t)}\b", plain)]
    if hype_hits:
        add("FAIL", "hype-copy", f"Banned hype terms found: {', '.join(hype_hits)}.")

    placeholder_pat = r"\b(?:" + "TO" + "DO|" + "TB" + "D|" + "FIX" + "ME)\b"
    if re.search(placeholder_pat, plain):
        add("FAIL", "placeholder-copy", "Contains unresolved placeholder marker.")

    fail_count = sum(1 for f in findings if f["level"] == "FAIL")
    warn_count = sum(1 for f in findings if f["level"] == "WARN")
    pass_count = sum(1 for f in findings if f["level"] == "PASS")
    score = max(0, 100 - fail_count * 25 - warn_count * 10)

    return {
        "command": "pricing-lint",
        "score": score,
        "facts": {
            "price_anchor_count": len(price_anchors),
            "tier_names": sorted({t.lower() for t in tier_names}),
            "has_billing_cadence": has_cadence,
            "has_recommended_anchor": has_recommended_anchor,
            "cta_count": len(ctas),
            "urgency_hits": len(urgency_hits),
            "vanity_hits": len(vanity_hits),
        },
        "findings": findings,
        "summary": {"fail": fail_count, "warn": warn_count, "pass": pass_count},
    }


def _print_report(report: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, indent=2))
        return
    print(f"[Beacon:{report['command']}] score={report['score']}/100 "
          f"(fail={report['summary']['fail']} warn={report['summary']['warn']} pass={report['summary']['pass']})")
    for f in report["findings"]:
        print(f"  [{f['level']}] {f['code']}: {f['message']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="beacon", description="Beacon SEO/GEO & CRO verification CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    seo_p = sub.add_parser("seo-audit", help="Audit HTML, canonical, robots.txt, llms.txt, and JSON-LD")
    seo_src = seo_p.add_mutually_exclusive_group(required=True)
    seo_src.add_argument("--file", help="Path to local HTML file")
    seo_src.add_argument("--url", help="Live URL to fetch and audit")
    seo_p.add_argument("--robots", help="Path to local robots.txt")
    seo_p.add_argument("--llms", help="Path to local llms.txt")
    seo_p.add_argument("--json", action="store_true", help="Emit JSON output")

    cro_p = sub.add_parser("cro-lint", help="Lint landing page or copy for CTA clarity, above-fold, and anti-hype rules")
    cro_p.add_argument("--file", required=True, help="Path to HTML or Markdown copy file")
    cro_p.add_argument("--json", action="store_true", help="Emit JSON output")

    geo_p = sub.add_parser("geo-audit", help="Score HTML or URL for AI Search Optimization (GEO/AEO) citability")
    geo_p.add_argument("target", nargs="?", help="Local HTML file path or http(s) URL")
    geo_p.add_argument("--file", help="Path to local HTML file")
    geo_p.add_argument("--url", help="Live URL to fetch and audit")
    geo_p.add_argument("--robots", help="Path to local robots.txt")
    geo_p.add_argument("--llms", help="Path to local llms.txt")
    geo_p.add_argument("--json", action="store_true", help="Emit JSON output")

    price_p = sub.add_parser("pricing-lint", help="Audit SaaS pricing/landing page for tier anchors, CTAs, and dark patterns")
    price_p.add_argument("target", nargs="?", help="Path to HTML or Markdown pricing file")
    price_p.add_argument("--file", help="Path to HTML or Markdown pricing file")
    price_p.add_argument("--json", action="store_true", help="Emit JSON output")

    sm_p = sub.add_parser("sitemap-audit", help="Validate sitemap.xml <loc> URLs, duplicates, and origin")
    sm_p.add_argument("file", help="Path to sitemap.xml file")
    sm_p.add_argument("--host", default=None, help="Expected host (e.g. example.com)")
    sm_p.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "seo-audit":
        robots_txt: str | None = None
        llms_txt: str | None = None
        if args.file:
            p = Path(args.file)
            html = p.read_text(encoding="utf-8")
            if args.robots:
                robots_txt = Path(args.robots).read_text(encoding="utf-8")
            elif (p.parent / "robots.txt").exists():
                robots_txt = (p.parent / "robots.txt").read_text(encoding="utf-8")
            if args.llms:
                llms_txt = Path(args.llms).read_text(encoding="utf-8")
            elif (p.parent / "llms.txt").exists():
                llms_txt = (p.parent / "llms.txt").read_text(encoding="utf-8")
        else:
            page = _fetch_page(args.url)
            html = page["body"]
            parsed = urlparse(args.url)
            base = f"{parsed.scheme}://{parsed.netloc}"
            if args.robots:
                robots_txt = Path(args.robots).read_text(encoding="utf-8")
            else:
                try:
                    _, robots_txt = _fetch_text(f"{base}/robots.txt")
                except (urllib.error.URLError, OSError):
                    robots_txt = None
            if args.llms:
                llms_txt = Path(args.llms).read_text(encoding="utf-8")
            else:
                try:
                    _, llms_txt = _fetch_text(f"{base}/llms.txt")
                except (urllib.error.URLError, OSError):
                    llms_txt = None
        if args.file:
            report = audit_seo(html, robots_txt=robots_txt, llms_txt=llms_txt)
        else:
            report = audit_seo(
                html,
                robots_txt=robots_txt,
                llms_txt=llms_txt,
                response_headers=page["headers"],
                ttfb_ms=page["ttfb_ms"],
                status_code=page["status"],
            )
        _print_report(report, args.json)
        return 1 if report["summary"]["fail"] > 0 else 0

    if args.command == "cro-lint":
        p = Path(args.file)
        content = p.read_text(encoding="utf-8")
        is_html = p.suffix.lower() in (".html", ".htm") or "<html" in content.lower() or "<h1" in content.lower()
        report = lint_cro(content, is_html=is_html)
        _print_report(report, args.json)
        return 1 if report["summary"]["fail"] > 0 else 0

    if args.command == "geo-audit":
        src_url = args.url or (args.target if args.target and args.target.startswith(("http://", "https://")) else None)
        src_file = args.file or (args.target if args.target and not src_url else None)
        if not src_url and not src_file:
            print("geo-audit requires a file path, URL, --file, or --url", file=sys.stderr)
            return 2
        robots_txt = None
        llms_txt = None
        if src_file:
            p = Path(src_file)
            html = p.read_text(encoding="utf-8")
            if args.robots:
                robots_txt = Path(args.robots).read_text(encoding="utf-8")
            elif (p.parent / "robots.txt").exists():
                robots_txt = (p.parent / "robots.txt").read_text(encoding="utf-8")
            if args.llms:
                llms_txt = Path(args.llms).read_text(encoding="utf-8")
            elif (p.parent / "llms.txt").exists():
                llms_txt = (p.parent / "llms.txt").read_text(encoding="utf-8")
        else:
            _, html = _fetch_text(src_url)
            parsed = urlparse(src_url)
            base = f"{parsed.scheme}://{parsed.netloc}"
            if args.robots:
                robots_txt = Path(args.robots).read_text(encoding="utf-8")
            else:
                try:
                    _, robots_txt = _fetch_text(f"{base}/robots.txt")
                except (urllib.error.URLError, OSError):
                    robots_txt = None
            if args.llms:
                llms_txt = Path(args.llms).read_text(encoding="utf-8")
            else:
                try:
                    _, llms_txt = _fetch_text(f"{base}/llms.txt")
                except (urllib.error.URLError, OSError):
                    llms_txt = None
        report = audit_geo(html, robots_txt=robots_txt, llms_txt=llms_txt)
        _print_report(report, args.json)
        return 1 if report["summary"]["fail"] > 0 else 0

    if args.command == "pricing-lint":
        src_file = args.file or args.target
        if not src_file:
            print("pricing-lint requires a file path or --file", file=sys.stderr)
            return 2
        p = Path(src_file)
        content = p.read_text(encoding="utf-8")
        is_html = p.suffix.lower() in (".html", ".htm") or "<html" in content.lower() or "<div" in content.lower()
        report = lint_pricing(content, is_html=is_html)
        _print_report(report, args.json)
        return 1 if report["summary"]["fail"] > 0 else 0

    if args.command == "sitemap-audit":
        xml_text = Path(args.file).read_text(encoding="utf-8")
        res = audit_sitemap(xml_text, expected_host=args.host)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
