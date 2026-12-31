import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BEACON_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BEACON_DIR))
import beacon  # noqa: E402


GOOD_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>FleetCover Policy Quotes for Motor Fleets</title>
  <meta name="description" content="Compare commercial motor insurance quotes across licensed West African underwriters with verified policy terms in minutes.">
  <link rel="canonical" href="https://fleetcover.example.com/motor-fleets">
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    "name": "FleetCover",
    "applicationCategory": "BusinessApplication"
  }
  </script>
</head>
<body>
  <header>
    <h1>Compare motor fleet quotes in three minutes</h1>
    <p>Enter vehicle count and coverage tier to receive binding quotes from licensed insurers.</p>
    <a class="btn-primary" href="/quote">Run fleet quote</a>
  </header>
</body>
</html>
"""

GOOD_ROBOTS = """User-agent: *
Allow: /

User-agent: GPTBot
Allow: /

User-agent: ClaudeBot
Allow: /
"""

GOOD_LLMS = """# FleetCover
> Commercial insurance quoting platform for regional businesses.

## Core Pages
- [Motor Fleet Quotes](https://fleetcover.example.com/motor-fleets): Compare licensed fleet policies
"""


class TestBeacon(unittest.TestCase):
    def test_seo_audit_passes_valid_bundle(self):
        report = beacon.audit_seo(GOOD_HTML, robots_txt=GOOD_ROBOTS, llms_txt=GOOD_LLMS)
        self.assertEqual(report["summary"]["fail"], 0)
        self.assertEqual(report["score"], 100)
        self.assertIn("SoftwareApplication", report["facts"]["jsonld_types"])

    def test_seo_audit_flags_missing_and_invalid_jsonld(self):
        bad_html = '<html><head><script type="application/ld+json">{bad json}</script></head><body></body></html>'
        report = beacon.audit_seo(bad_html, robots_txt="", llms_txt="no header")
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("missing-title", codes)
        self.assertIn("missing-meta-description", codes)
        self.assertIn("missing-canonical", codes)
        self.assertIn("missing-h1", codes)
        self.assertIn("invalid-jsonld", codes)
        self.assertIn("invalid-robots-txt", codes)
        self.assertIn("invalid-llms-txt", codes)
        self.assertGreater(report["summary"]["fail"], 0)

    def test_cro_lint_passes_clean_html(self):
        report = beacon.lint_cro(GOOD_HTML, is_html=True)
        self.assertEqual(report["summary"]["fail"], 0)
        self.assertEqual(report["score"], 100)

    def test_cro_lint_flags_hype_emdash_and_vague_cta(self):
        bad_html = """<html><body>
        <h1>Unlock seamless AI synergy for teams — today</h1>
        <button>Get Started</button>
        </body></html>"""
        report = beacon.lint_cro(bad_html, is_html=True)
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("hype-copy", codes)
        self.assertIn("vague-cta", codes)
        self.assertIn("em-dash", codes)
        self.assertGreater(report["summary"]["fail"], 0)

    def test_cli_exit_codes_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            html_path = tmp_dir / "index.html"
            html_path.write_text(GOOD_HTML, encoding="utf-8")
            (tmp_dir / "robots.txt").write_text(GOOD_ROBOTS, encoding="utf-8")
            (tmp_dir / "llms.txt").write_text(GOOD_LLMS, encoding="utf-8")

            res = subprocess.run(
                [sys.executable, str(BEACON_DIR / "beacon.py"), "seo-audit", "--file", str(html_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            self.assertEqual(data["score"], 100)

            cro_res = subprocess.run(
                [sys.executable, str(BEACON_DIR / "beacon.py"), "cro-lint", "--file", str(html_path), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cro_res.returncode, 0, cro_res.stderr)

    def test_geo_audit_passes_citable_html_and_flags_fluff(self):
        citable_html = """<!doctype html>
<html><head>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "FAQPage", "name": "FleetCover Fleet FAQ", "url": "https://fleetcover.example.com/faq", "mainEntity": []}
</script>
</head><body>
<h1>What is commercial fleet insurance?</h1>
<p>Commercial fleet insurance is a single master policy covering 5 or more business vehicles at 22% lower cost than individual policies.</p>
<h2>How fast are claims settled?</h2>
<p>Licensed underwriters settle 94% of verified claims within 48 hours using digital telematics logs and $2,500 automated thresholds.</p>
<table><tr><th>Tier</th><th>Rate</th></tr><tr><td>Fleet 10</td><td>$140/mo</td></tr></table>
<ul><li>Third-party liability</li><li>Collision repair</li></ul>
</body></html>"""
        good = beacon.audit_geo(citable_html, robots_txt=GOOD_ROBOTS, llms_txt=GOOD_LLMS)
        self.assertEqual(good["summary"]["fail"], 0)
        self.assertGreaterEqual(good["score"], 90)
        self.assertTrue(good["facts"]["answer_first_lead"])

        fluff_html = "<html><body><h1>Welcome</h1><p>Unlock seamless synergy and elevate your world-class journey today.</p></body></html>"
        bad = beacon.audit_geo(fluff_html)
        codes = {f["code"] for f in bad["findings"]}
        self.assertIn("weak-answer-lead", codes)
        self.assertIn("no-concrete-numbers", codes)
        self.assertIn("missing-entity-graph", codes)
        self.assertIn("fluff-hype", codes)
        self.assertGreater(bad["summary"]["fail"], 0)

    def test_pricing_lint_passes_clear_tiers_and_flags_dark_patterns(self):
        good_pricing = """<html><body>
        <h1>Transparent Fleet Pricing</h1>
        <div><h2>Starter</h2><p>$49/month</p><a class="btn" href="/start">Start Starter Trial</a></div>
        <div><h2>Pro</h2><span>Most Popular</span><p>$149/month</p><a class="btn" href="/pro">Deploy Pro Plan</a></div>
        <div><h2>Enterprise</h2><p>Custom pricing</p><a class="btn" href="/sales">Book Fleet Demo</a></div>
        </body></html>"""
        good = beacon.lint_pricing(good_pricing, is_html=True)
        self.assertEqual(good["summary"]["fail"], 0)
        self.assertEqual(good["score"], 100)

        bad_pricing = """<html><body>
        <h1>Best Platform</h1>
        <p>Only 3 spots left! Offer ends tonight! 100x faster guaranteed ROI for millions of happy users.</p>
        <button>Get Started</button>
        </body></html>"""
        bad = beacon.lint_pricing(bad_pricing, is_html=True)
        codes = {f["code"] for f in bad["findings"]}
        self.assertIn("missing-tier-anchor", codes)
        self.assertIn("vague-pricing-cta", codes)
        self.assertIn("fake-urgency", codes)
        self.assertIn("vanity-metrics", codes)
        self.assertGreater(bad["summary"]["fail"], 0)

    def test_geo_and_pricing_cli_subcommands(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            p_html = tmp_dir / "pricing.html"
            p_html.write_text(
                '<html><body><h1>Pricing</h1><p>$29/month Starter, $99/month Pro, Most Popular</p>'
                '<a class="btn" href="/buy">Start 14-Day Trial</a></body></html>',
                encoding="utf-8",
            )
            res = subprocess.run(
                [sys.executable, str(BEACON_DIR / "beacon.py"), "pricing-lint", str(p_html), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(json.loads(res.stdout)["command"], "pricing-lint")

            g_html = tmp_dir / "geo.html"
            g_html.write_text(GOOD_HTML, encoding="utf-8")
            (tmp_dir / "robots.txt").write_text(GOOD_ROBOTS, encoding="utf-8")
            (tmp_dir / "llms.txt").write_text(GOOD_LLMS, encoding="utf-8")
            g_res = subprocess.run(
                [sys.executable, str(BEACON_DIR / "beacon.py"), "geo-audit", str(g_html), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertIn(g_res.returncode, (0, 1))
            self.assertEqual(json.loads(g_res.stdout)["command"], "geo-audit")

    def test_open_seo_spa_heading_skip_alt_and_sitemap_audit(self):
        spa_html = '<html><head><title>App</title></head><body><div id="root"></div><script src="/app.js"></script></body></html>'
        spa_res = beacon.audit_seo(spa_html)
        codes = {f["code"] for f in spa_res["findings"]}
        self.assertIn("javascript-rendering-suspected", codes)

        skip_html = '<html><head><title>Valid Page Title Here</title><meta name="description" content="' + ("x" * 90) + '"><link rel="canonical" href="https://example.com/"></head><body><h1>Main</h1><h3>Skipped</h3><img src="a.png"></body></html>'
        skip_res = beacon.audit_seo(skip_html)
        skip_codes = {f["code"] for f in skip_res["findings"]}
        self.assertIn("heading-order-skip", skip_codes)
        self.assertIn("images-missing-alt", skip_codes)

        bad_sm = "<urlset><url><loc>https://example.com/a</loc></url><url><loc>https://example.com/a</loc></url><url><loc>https://other.com/b</loc></url></urlset>"
        sm_res = beacon.audit_sitemap(bad_sm, expected_host="example.com")
        self.assertFalse(sm_res["ok"])
        self.assertEqual(sm_res["duplicate_urls"], ["https://example.com/a"])
        self.assertEqual(sm_res["cross_origin_urls"], ["https://other.com/b"])

    def test_http_headers_ttfb_and_waf_challenge(self):
        html = '<html><head><title>Valid Page Title Here</title><meta name="description" content="' + ("x" * 90) + '"><link rel="canonical" href="https://example.com/a"></head><body><h1>Main</h1><p>Just a moment... cloudflare</p></body></html>'
        res = beacon.audit_seo(
            html,
            response_headers={
                "X-Robots-Tag": "noindex, nofollow",
                "Link": '<https://example.com/b>; rel="canonical"',
                "cf-mitigated": "challenge",
            },
            ttfb_ms=1850.0,
            status_code=403,
        )
        codes = {f["code"] for f in res["findings"]}
        self.assertIn("header-noindex", codes)
        self.assertIn("canonical-conflict", codes)
        self.assertIn("waf-bot-challenge", codes)
        self.assertIn("slow-response", codes)

    def test_studio_installer_check_json(self) -> None:
        install_py = Path(__file__).resolve().parents[1] / "setup" / "install.py"
        proc = subprocess.run([sys.executable, str(install_py), "--check", "--json"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["studio"], "Beacon")
        self.assertIn("core", payload["profiles"])


if __name__ == "__main__":
    unittest.main()
