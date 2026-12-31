#!/usr/bin/env python3
"""Beacon Studio — Cross-platform environment checker & profile installer."""

from __future__ import annotations

import argparse
import json
import shutil
import sys

PROFILES = {
    "core": {"hardware": "CPU", "description": "Stdlib Python SEO, GEO, sitemap, CRO & pricing gates"},
    "lighthouse": {"hardware": "CPU", "description": "Node.js & Lighthouse CLI for live Core Web Vitals & SEO probes"},
}


def _check_bin(name: str, hint: str) -> dict:
    p = shutil.which(name)
    return {"name": name, "present": bool(p), "path": p or "", "hint": hint}


def run_check(as_json: bool = False) -> int:
    binaries = [
        _check_bin("python", "Python 3.10+"),
        _check_bin("node", "Node.js 20+ for Lighthouse"),
        _check_bin("npx", "Bundled with Node.js"),
        _check_bin("lighthouse", "Optional: npm i -g lighthouse"),
        _check_bin("curl", "HTTP header & robots.txt inspection"),
    ]
    report = {"studio": "Beacon", "platform": sys.platform, "binaries": binaries, "profiles": list(PROFILES)}
    if as_json:
        print(json.dumps(report, indent=2))
        return 0
    for b in binaries:
        print(f"  [{'OK  ' if b['present'] else 'MISS'}] {b['name']:<12} {b['path'] or b['hint']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Beacon Studio environment checker & installer")
    p.add_argument("profile", nargs="?", help=f"Profile ({', '.join(PROFILES)}, all)")
    p.add_argument("--check", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    if args.check:
        return run_check(as_json=args.json)
    if args.profile in ("core", "lighthouse", "all"):
        if args.profile in ("core", "all"):
            print("[Beacon] Core SEO/GEO/CRO gates run natively on stdlib Python.")
        if args.profile in ("lighthouse", "all"):
            print("[Beacon] Run live audits with: npx lighthouse <url> --only-categories=seo,performance")
        return 0
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
