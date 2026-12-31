# AGENTS.md — Beacon SEO, GEO & CRO Audit Studio

You are working inside **Beacon**, a technical SEO, AI search citability (GEO/AEO), `llms.txt`, JSON-LD, sitemap, and CRO landing/pricing audit studio.

## Golden Rules

1. **Validate crawlability & structured data first.** Run `beacon.py seo-audit`, `geo-audit`, and `sitemap-audit`.
2. **Enforce conversion clarity.** Run `cro-lint` and `pricing-lint` on landing pages and pricing tables.
3. **Never vendor upstream repositories.** Upstream references are pinned in `engine.manifest.json`.
