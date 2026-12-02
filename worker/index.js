const STYLES = [
  "matrix-rain",
  "severance-mdr",
  "terminal-amber",
  "terminal-hacker",
  "terminal-macos",
  "space-invaders",
];

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const theme = url.searchParams.get("theme") === "light" ? "light" : "dark";
    const style = STYLES[Math.floor(Math.random() * STYLES.length)];
    const key = `${style}-${theme}.svg`;

    const svg = await env.PROFILE_SVGS.get(key);
    if (!svg) {
      return new Response("SVG not found", { status: 404 });
    }

    return new Response(svg, {
      headers: {
        "Content-Type": "image/svg+xml",
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
      },
    });
  },
};

