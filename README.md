<p align="center">
  <img src="assets/banner.svg" alt="Beacon SEO & CRO Studio Banner" width="100%" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-2.0.0-eab308?style=flat-square" alt="Version 2.0.0" />
  <img src="https://img.shields.io/badge/tier-audit--studio-facc15?style=flat-square" alt="Audit Studio" />
  <img src="https://img.shields.io/badge/license-MIT-10b981?style=flat-square" alt="MIT License" />
</p>

# Beacon

**Technical SEO, AI search citability (`GEO`), and conversion copy — audited in one pass.**

Launching a landing page with conflicting canonicals, missing `llms.txt`, broken JSON-LD, or vague hero CTAs quietly kills organic and AI-search traffic. **Beacon** gives your agent a deterministic audit studio for HTML pages, sitemaps, HTTP headers, `llms.txt`, and pricing tables.

## Quickstart

```bash
git clone https://github.com/Ottailo/Beacon.git
cd Beacon
python setup/install.py --check
python setup/install.py core
```

## Deterministic Gates (`beacon.py`)

* `seo-audit`: Checks title, meta description, canonical, H1, `robots.txt`, JSON-LD schemas, and WAF/noindex HTTP headers.
* `geo-audit`: Validates `llms.txt` structure, AI crawler access, and direct-answer citability.
* `sitemap-audit`: Inspects XML sitemaps for malformed URLs and structure issues.
* `cro-lint` / `pricing-lint`: Audits above-the-fold clarity, action CTAs, pricing tier anchoring, and placeholder copy.

## Works Anywhere

Runs on stdlib Python — clone into `~/Downloads/Beacon` or any marketing/web repo and run immediately.

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
