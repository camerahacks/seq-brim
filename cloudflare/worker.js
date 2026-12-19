// Cloudflare Worker: serves https://dphacks.com/seq-brim/ from GitHub Pages.
// Route: dphacks.com/seq-brim*   (everything else on dphacks.com stays on WordPress)
const ORIGIN = "https://camerahacks.github.io";
const PREFIX = "/seq-brim";

export default {
  async fetch(request) {
    const url = new URL(request.url);

    // The route pattern also matches paths like /seq-brimfoo: hand those back to the site.
    if (url.pathname !== PREFIX && !url.pathname.startsWith(PREFIX + "/")) {
      return fetch(request);
    }

    // The page uses relative paths, so it needs the trailing slash.
    if (url.pathname === PREFIX) {
      return Response.redirect(`${url.origin}${PREFIX}/${url.search}`, 301);
    }

    const upstream = new URL(url.pathname + url.search, ORIGIN);
    const resp = await fetch(new Request(upstream, request), { redirect: "manual" });

    // Keep GitHub's own redirects (e.g. adding a trailing slash) on dphacks.com.
    const location = resp.headers.get("Location");
    if (location && location.startsWith(ORIGIN)) {
      const headers = new Headers(resp.headers);
      headers.set("Location", url.origin + location.slice(ORIGIN.length));
      return new Response(resp.body, { status: resp.status, headers });
    }
    return resp;
  },
};
