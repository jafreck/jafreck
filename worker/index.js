const STYLES = [
  "matrix-rain",
  "severance-mdr",
  "terminal-amber",
  "terminal-hacker",
  "terminal-macos",
  "space-invaders",
];

const SVG_HEADERS = {
  "Content-Type": "image/svg+xml",
  "Cache-Control": "no-cache, no-store, must-revalidate",
  "Pragma": "no-cache",
  "Expires": "0",
};

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const theme = url.searchParams.get("theme") === "light" ? "light" : "dark";
    const pathname = url.pathname.replace(/\/+$/, "");

    let key;
    if (pathname.startsWith("/pin/")) {
      const slug = pathname.slice("/pin/".length).toLowerCase();
      if (!/^[a-z0-9._-]+$/.test(slug)) {
        return new Response("Invalid pin name", { status: 400 });
      }
      key = `pin-${slug}-${theme}.svg`;
    } else {
      const style = STYLES[Math.floor(Math.random() * STYLES.length)];
      key = `${style}-${theme}.svg`;
    }

    const svg = await env.PROFILE_SVGS.get(key);
    if (!svg) {
      return new Response("SVG not found", { status: 404 });
    }

    return new Response(svg, { headers: SVG_HEADERS });
  },
};

