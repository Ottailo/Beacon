# Beacon

Technical SEO, AI search citability (GEO/AEO), and conversion copy audit CLI.

## What It Does

* `seo-audit`: Checks `<title>`, meta description, canonical tags, `H1`–`H6` hierarchy, missing `img` `alt`, SPA JS-shell rendering, `robots.txt` (AI search vs training bots + `Sitemap:`), `llms.txt` presence, and `Schema.org` JSON-LD validity.
* `sitemap-audit`: Validates `sitemap.xml` `<loc>` URLs for syntax, duplicates, and same-origin host consistency.
* `geo-audit`: Scores answer-first lead density, question headings, structured lists/tables, and entity graph completeness for AI answer engines.
* `cro-lint`: Audits landing pages for concrete CTA verbs, above-the-fold clarity, and absence of hype copy.
* `pricing-lint`: Validates pricing pages for clear tier anchors, billing cadence, and honest copy without fake urgency.

## Usage

```bash
python beacon.py seo-audit https://example.com --json
python beacon.py geo-audit --file ./dist/index.html --llms ./public/llms.txt
python beacon.py pricing-lint --file ./src/pages/Pricing.html
```

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
