#!/usr/bin/env python3
"""Generate Style B (terminal-accented) pinned repository SVGs from pins.toml.

Fetches live repository metadata (description, primary language + color,
stars, forks, license) via the GitHub GraphQL API and writes dark & light
SVG cards to assets/pin-<repo>-<theme>.svg for upload to Cloudflare KV.

Usage:
    python scripts/generate_pins.py                  # generate SVGs only
    python scripts/generate_pins.py --update-readme  # generate SVGs + sync README.md
    python scripts/generate_pins.py --readme-only    # sync README.md from pins.toml only
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "pins.toml"
README_PATH = ROOT / "README.md"
ASSETS = ROOT / "assets"

CARD_W = 415
CARD_H = 128
FONT_MONO = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

PINS_START = "<!-- PINS:START -->"
PINS_END = "<!-- PINS:END -->"

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "pill_bg": "#161b22",
        "pill_border": "#30363d",
        "text_muted": "#8b949e",
        "text_dim": "#6e7681",
        "accents": {
            "blue": "#58a6ff",
            "green": "#3fb950",
            "purple": "#bc8cff",
            "amber": "#d29922",
            "red": "#f85149",
            "cyan": "#39c5cf",
        },
    },
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "pill_bg": "#f6f8fa",
        "pill_border": "#d0d7de",
        "text_muted": "#57606a",
        "text_dim": "#6e7781",
        "accents": {
            "blue": "#0969da",
            "green": "#1a7f37",
            "purple": "#8250df",
            "amber": "#9a6700",
            "red": "#cf222e",
            "cyan": "#0e7490",
        },
    },
}

STAR_PATH = (
    "M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 "
    ".416 1.279l-3.046 2.97.719 4.192a.751.751 0 0 1-1.088.791L8 12.347"
    "l-3.766 1.98a.75.75 0 0 1-1.088-.79l.72-4.194L.818 6.374a.75.75 0 "
    "0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 .25Z"
)

FORK_PATH = (
    "M5 5.372v.878c0 .414.336.75.75.75h4.5a.75.75 0 0 0 .75-.75v-.878"
    "a2.25 2.25 0 1 1 1.5 0v.878a2.25 2.25 0 0 1-2.25 2.25h-1.5v2.128"
    "a2.251 2.251 0 1 1-1.5 0V8.5h-1.5A2.25 2.25 0 0 1 3.5 6.25v-.878"
    "a2.25 2.25 0 1 1 1.5 0ZM5 3.25a.75.75 0 1 0-1.5 0 .75.75 0 0 0 "
    "1.5 0Zm6.75.75a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Zm-3 8.75"
    "a.75.75 0 1 0-1.5 0 .75.75 0 0 0 1.5 0Z"
)


def load_config():
    with CONFIG_PATH.open("rb") as f:
        cfg = tomllib.load(f)

    default_owner = cfg.get("username", "jafreck")
    worker_url = cfg.get("worker_url", "https://profile-stats.jafreck.workers.dev").rstrip("/")
    sections = []
    for sec in cfg.get("sections", []):
        repos = []
        for entry in sec.get("repos", []):
            if isinstance(entry, str):
                repos.append(
                    {
                        "owner": default_owner,
                        "name": entry,
                        "badge": sec.get("badge", ""),
                        "description": None,
                    }
                )
            else:
                repos.append(
                    {
                        "owner": entry.get("owner", default_owner),
                        "name": entry["name"],
                        "badge": entry.get("badge", sec.get("badge", "")),
                        "description": entry.get("description"),
                    }
                )
        sections.append(
            {
                "id": sec["id"],
                "title": sec["title"],
                "accent": sec.get("accent", "blue"),
                "badge": sec.get("badge", ""),
                "repos": repos,
            }
        )
    return default_owner, worker_url, sections


def resolve_token():
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        return token
    try:
        out = subprocess.check_output(["gh", "auth", "token"], stderr=subprocess.DEVNULL)
        token = out.decode("utf-8").strip()
        if token:
            return token
    except (OSError, subprocess.CalledProcessError):
        pass
    raise RuntimeError("GITHUB_TOKEN is not set and `gh auth token` is unavailable")


def gql(query, token):
    body = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-pins-generator",
        },
    )
    with urllib.request.urlopen(req) as r:
        resp = json.loads(r.read().decode("utf-8"))
    if "errors" in resp:
        raise RuntimeError(f"GitHub GraphQL error: {resp['errors']}")
    return resp["data"]


def fetch_repos(repo_specs, token):
    fragments = []
    for idx, spec in enumerate(repo_specs):
        owner = json.dumps(spec["owner"])
        name = json.dumps(spec["name"])
        fragments.append(
            f"r{idx}: repository(owner: {owner}, name: {name}) {{"
            " name owner { login } url description"
            " primaryLanguage { name color }"
            " stargazerCount forkCount"
            " licenseInfo { spdxId }"
            " isArchived }"
        )
    query = "query { " + " ".join(fragments) + " }"
    data = gql(query, token)

    results = {}
    for idx, spec in enumerate(repo_specs):
        node = data.get(f"r{idx}")
        if not node:
            raise RuntimeError(f"Repository not found or inaccessible: {spec['owner']}/{spec['name']}")
        results[(spec["owner"], spec["name"])] = node
    return results


def slug_for_repo(owner, name, default_owner):
    raw = name if owner == default_owner else f"{owner}-{name}"
    return re.sub(r"[^a-z0-9._-]+", "-", raw.lower()).strip("-")


def format_count(n):
    if n >= 1000:
        return f"{n / 1000:.1f}k".replace(".0k", "k")
    return str(n)


def wrap_description(text, max_chars=52, max_lines=2):
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return []

    words = cleaned.split(" ")
    lines = []
    current = ""

    for idx, word in enumerate(words):
        candidate = word if not current else f"{current} {word}"
        if len(candidate) <= max_chars:
            current = candidate
            continue

        if len(lines) + 1 == max_lines:
            # Final line: stop cleanly at the last whole word and append an ellipsis.
            if not current:
                current = word[: max_chars - 1].rstrip(" ,;:-—/(") + "…"
            else:
                current = current[: max_chars - 1].rstrip(" ,;:-—/(") + "…"
            lines.append(current)
            return lines

        if current:
            lines.append(current)
            current = word
        else:
            lines.append(word[:max_chars])
            current = word[max_chars:]

        # If this was the very last word and it still overflows, truncate on the final line.
        if idx == len(words) - 1 and len(current) > max_chars:
            current = current[: max_chars - 1].rstrip() + "…"

    if current:
        lines.append(current)
    return lines[:max_lines]


def render_card_svg(repo, accent_name, badge, description_override, theme_name, slug):
    theme = THEMES[theme_name]
    accent = theme["accents"].get(accent_name, theme["accents"]["blue"])
    owner = repo["owner"]["login"]
    name = repo["name"]
    description = description_override if description_override is not None else (repo.get("description") or "")
    lines = wrap_description(description, max_chars=52, max_lines=2)

    badge_text = badge or ("archived" if repo.get("isArchived") else "")
    pill_svg = ""
    name_max_chars = 34
    if badge_text:
        pill_w = max(46, int(round(len(badge_text) * 6.8 + 16)))
        pill_x = CARD_W - 15 - pill_w
        pill_cx = pill_x + pill_w / 2
        pill_svg = (
            f'  <rect x="{pill_x}" y="14" width="{pill_w}" height="20" rx="4"'
            f' fill="{theme["pill_bg"]}" stroke="{theme["pill_border"]}" />\n'
            f'  <text x="{pill_cx:.1f}" y="28" text-anchor="middle"'
            f' font-family="{FONT_MONO}" font-size="10.5"'
            f' fill="{theme["text_muted"]}">{escape(badge_text)}</text>\n'
        )
        name_max_chars = max(16, int((pill_x - 42) / 8.4))

    full_label = f"{owner}/{name}"
    if len(full_label) > name_max_chars:
        display_owner = ""
        display_name = name[: name_max_chars - 1] + "…" if len(name) > name_max_chars else name
    else:
        display_owner = f"{owner}/"
        display_name = name

    desc_svg = ""
    if lines:
        for i, line in enumerate(lines):
            y = 56 + i * 17
            desc_svg += (
                f'  <text x="18" y="{y}" font-family="{FONT_MONO}" font-size="11.5"'
                f' fill="{theme["text_muted"]}">{escape(line)}</text>\n'
            )
    else:
        desc_svg = (
            f'  <text x="18" y="56" font-family="{FONT_MONO}" font-size="11.5"'
            f' font-style="italic" fill="{theme["text_dim"]}">No description</text>\n'
        )

    # Footer metadata: language dot + name, stars (>0), forks (>0), right-aligned license
    footer_parts = []
    cursor_x = 18.0
    lang = repo.get("primaryLanguage")
    if lang and lang.get("name"):
        lang_name = lang["name"]
        lang_color = lang.get("color") or theme["text_muted"]
        footer_parts.append(
            f'  <circle cx="{cursor_x + 4.5:.1f}" cy="105" r="4.5" fill="{escape(lang_color)}" />'
        )
        footer_parts.append(
            f'  <text x="{cursor_x + 15:.1f}" y="109" font-family="{FONT_MONO}"'
            f' font-size="11.5" fill="{theme["text_muted"]}">{escape(lang_name)}</text>'
        )
        cursor_x += 15 + len(lang_name) * 7.0 + 18

    stars = repo.get("stargazerCount") or 0
    if stars > 0:
        star_label = format_count(stars)
        footer_parts.append(
            f'  <g transform="translate({cursor_x:.1f}, 98.5) scale(0.75)" fill="{theme["text_muted"]}">'
            f'<path d="{STAR_PATH}" /></g>'
        )
        footer_parts.append(
            f'  <text x="{cursor_x + 16:.1f}" y="109" font-family="{FONT_MONO}"'
            f' font-size="11.5" fill="{theme["text_muted"]}">{escape(star_label)}</text>'
        )
        cursor_x += 16 + len(star_label) * 7.0 + 16

    forks = repo.get("forkCount") or 0
    if forks > 0:
        fork_label = format_count(forks)
        footer_parts.append(
            f'  <g transform="translate({cursor_x:.1f}, 98.5) scale(0.75)" fill="{theme["text_muted"]}">'
            f'<path d="{FORK_PATH}" /></g>'
        )
        footer_parts.append(
            f'  <text x="{cursor_x + 15:.1f}" y="109" font-family="{FONT_MONO}"'
            f' font-size="11.5" fill="{theme["text_muted"]}">{escape(fork_label)}</text>'
        )
        cursor_x += 15 + len(fork_label) * 7.0 + 16

    license_info = repo.get("licenseInfo") or {}
    spdx = (license_info.get("spdxId") or "").strip()
    if spdx and spdx != "NOASSERTION":
        footer_parts.append(
            f'  <text x="{CARD_W - 16}" y="109" text-anchor="end" font-family="{FONT_MONO}"'
            f' font-size="11" fill="{theme["text_dim"]}">{escape(spdx)}</text>'
        )

    footer_svg = "\n".join(footer_parts) + ("\n" if footer_parts else "")
    clip_id = f"card-clip-{slug}-{theme_name}"

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_W}" height="{CARD_H}"'
        f' viewBox="0 0 {CARD_W} {CARD_H}" role="img"'
        f' aria-label="{escape(owner)}/{escape(name)}">\n'
        f"  <defs>\n"
        f'    <clipPath id="{clip_id}">\n'
        f'      <rect x="0.5" y="0.5" width="{CARD_W - 1}" height="{CARD_H - 1}" rx="6" />\n'
        f"    </clipPath>\n"
        f"  </defs>\n"
        f'  <g clip-path="url(#{clip_id})">\n'
        f'    <rect x="0" y="0" width="{CARD_W}" height="{CARD_H}" fill="{theme["bg"]}" />\n'
        f'    <rect x="0" y="0" width="4" height="{CARD_H}" fill="{accent}" />\n'
        f"  </g>\n"
        f'  <rect x="0.5" y="0.5" width="{CARD_W - 1}" height="{CARD_H - 1}" rx="6"'
        f' fill="none" stroke="{theme["border"]}" />\n'
        f'  <text x="18" y="30" font-family="{FONT_MONO}" font-size="14"'
        f' font-weight="700" fill="{accent}">&gt;</text>\n'
        f'  <text x="32" y="30" font-family="{FONT_MONO}" font-size="14"'
        f' fill="{theme["text_muted"]}">{escape(display_owner)}'
        f'<tspan font-weight="700" fill="{accent}">{escape(display_name)}</tspan></text>\n'
        f"{pill_svg}"
        f"{desc_svg}"
        f"{footer_svg}"
        f"</svg>\n"
    )


def render_readme_section(default_owner, worker_url, sections):
    blocks = []
    for sec in sections:
        title = sec["title"]
        match = re.match(r"^(\d+\s*//)\s*(.+)$", title)
        if match:
            heading = f"### `{match.group(1)}` {match.group(2)}"
        else:
            heading = f"### {title}"

        lines = [heading, ""]
        repos = sec["repos"]
        for i in range(0, len(repos), 2):
            row = repos[i : i + 2]
            lines.append("<p>")
            for j, spec in enumerate(row):
                owner = spec["owner"]
                name = spec["name"]
                slug = slug_for_repo(owner, name, default_owner)
                repo_url = f"https://github.com/{owner}/{name}"
                dark_url = f"{worker_url}/pin/{slug}?theme=dark"
                light_url = f"{worker_url}/pin/{slug}?theme=light"
                lines.append(f'  <a href="{repo_url}">')
                lines.append("    <picture>")
                lines.append(f'      <source media="(prefers-color-scheme: dark)" srcset="{dark_url}" />')
                lines.append(f'      <source media="(prefers-color-scheme: light)" srcset="{light_url}" />')
                lines.append(f'      <img src="{dark_url}" alt="{owner}/{name}" width="48.5%" />')
                lines.append("    </picture>")
                lines.append("  </a>")
                if j == 0 and len(row) == 2:
                    lines.append("  &nbsp;")
            lines.append("</p>")
        blocks.append("\n".join(lines))

    return f"{PINS_START}\n\n" + "\n\n".join(blocks) + f"\n\n{PINS_END}"


def update_readme(default_owner, worker_url, sections):
    content = README_PATH.read_text(encoding="utf-8")
    rendered = render_readme_section(default_owner, worker_url, sections)

    if PINS_START in content and PINS_END in content:
        pattern = re.compile(
            re.escape(PINS_START) + r".*?" + re.escape(PINS_END),
            re.DOTALL,
        )
        updated = pattern.sub(rendered, content, count=1)
    else:
        updated = content.rstrip() + "\n\n" + rendered + "\n"

    README_PATH.write_text(updated, encoding="utf-8")
    print(f"Updated {README_PATH.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description="Generate pinned repository SVGs from pins.toml")
    parser.add_argument("--update-readme", action="store_true", help="Also sync the pinned block in README.md")
    parser.add_argument("--readme-only", action="store_true", help="Only sync README.md without fetching GitHub data")
    args = parser.parse_args()

    default_owner, worker_url, sections = load_config()

    if not args.readme_only:
        all_specs = [spec for sec in sections for spec in sec["repos"]]
        token = resolve_token()
        repo_data = fetch_repos(all_specs, token)

        ASSETS.mkdir(parents=True, exist_ok=True)
        generated = 0
        for sec in sections:
            accent = sec["accent"]
            for spec in sec["repos"]:
                repo = repo_data[(spec["owner"], spec["name"])]
                slug = slug_for_repo(spec["owner"], spec["name"], default_owner)
                for theme_name in ("dark", "light"):
                    svg = render_card_svg(
                        repo=repo,
                        accent_name=accent,
                        badge=spec["badge"],
                        description_override=spec["description"],
                        theme_name=theme_name,
                        slug=slug,
                    )
                    out = ASSETS / f"pin-{slug}-{theme_name}.svg"
                    out.write_text(svg, encoding="utf-8")
                    generated += 1
        print(f"Generated {generated} pinned repo SVGs in {ASSETS.relative_to(ROOT)}/")

    if args.update_readme or args.readme_only:
        update_readme(default_owner, worker_url, sections)


if __name__ == "__main__":
    main()
