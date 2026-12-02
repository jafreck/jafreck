#!/usr/bin/env python3
"""Upload generated SVGs from assets/ to Cloudflare KV."""

import json
import os
import sys
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
WRANGLER_TOML = ROOT / "worker" / "wrangler.toml"
KV_BINDING = "PROFILE_SVGS"


def load_kv_config():
    with WRANGLER_TOML.open("rb") as f:
        cfg = tomllib.load(f)

    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or cfg.get("account_id")
    namespace_id = os.environ.get("CLOUDFLARE_KV_NAMESPACE_ID")
    if not namespace_id:
        for ns in cfg.get("kv_namespaces", []):
            if ns.get("binding") == KV_BINDING:
                namespace_id = ns.get("id")
                break

    if not account_id or not namespace_id:
        raise RuntimeError(
            f"Missing account_id or {KV_BINDING} namespace id in {WRANGLER_TOML}"
        )
    return account_id, namespace_id


def main():
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not token:
        print("Error: CLOUDFLARE_API_TOKEN is not set", file=sys.stderr)
        sys.exit(1)

    svg_files = sorted(ASSETS.glob("*.svg"))
    if not svg_files:
        print(f"Error: no SVG files found in {ASSETS}", file=sys.stderr)
        sys.exit(1)

    account_id, namespace_id = load_kv_config()
    payload = [
        {"key": path.name, "value": path.read_text(encoding="utf-8")}
        for path in svg_files
    ]

    url = (
        f"https://api.cloudflare.com/client/v4/accounts/{account_id}"
        f"/storage/kv/namespaces/{namespace_id}/bulk"
    )
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="PUT",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-stats-kv-upload",
        },
    )

    try:
        with urllib.request.urlopen(req) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        print(f"Cloudflare KV upload failed ({e.code}): {detail}", file=sys.stderr)
        sys.exit(1)

    if not body.get("success"):
        print(f"Cloudflare KV upload error: {body}", file=sys.stderr)
        sys.exit(1)

    unsuccessful = (body.get("result") or {}).get("unsuccessful_keys") or []
    if unsuccessful:
        print(f"Cloudflare KV partial upload failure: {unsuccessful}", file=sys.stderr)
        sys.exit(1)

    print(f"Uploaded {len(payload)} SVGs to Cloudflare KV ({KV_BINDING}):")
    for item in payload:
        print(f"  - {item['key']} ({len(item['value'])} bytes)")


if __name__ == "__main__":
    main()
