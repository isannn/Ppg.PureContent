// PureContent subtitle proxy — Cloudflare Worker (FR-031).
// Fetches YouTube timedtext URLs server-side from a CF edge IP, bypassing
// IP-scoped timedtext bans. Deploy: dash.cloudflare.com → Workers → Create.
//
// Usage: GET https://<worker>.workers.dev/?u=<url-encoded timedtext url>
export default {
  async fetch(request) {
    const url = new URL(request.url);
    const u = url.searchParams.get("u");
    if (!u) return new Response("missing ?u=", { status: 400 });

    let target;
    try {
      target = new URL(u);
    } catch {
      return new Response("bad url", { status: 400 });
    }
    // only YouTube caption endpoints allowed — open proxy would be abused
    const host = target.hostname;
    if (
      host !== "www.youtube.com" &&
      !host.endsWith(".youtube.com")
    ) {
      return new Response("forbidden host", { status: 403 });
    }

    let resp;
    try {
      resp = await fetch(target.toString(), {
        headers: {
          "User-Agent":
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
          Accept: "*/*",
          "Accept-Language": "en-US,en;q=0.9",
          Referer: "https://www.youtube.com/",
        },
        redirect: "follow",
      });
    } catch (e) {
      return new Response("upstream error: " + e, { status: 502 });
    }

    return new Response(resp.body, {
      status: resp.status,
      headers: {
        "Content-Type":
          resp.headers.get("Content-Type") || "text/plain; charset=utf-8",
        "Cache-Control": "no-store",
      },
    });
  },
};
