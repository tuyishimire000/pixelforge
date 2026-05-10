import { serve } from "bun";
import { join } from "path";

const isProd = process.env.NODE_ENV === "production";
const port = Number(process.env.PORT) || 3000;

if (isProd) {
  const DIST = join(import.meta.dir, "..", "dist");
  const IMMUTABLE = "public, max-age=31536000, immutable";
  const NO_CACHE = "no-cache";
  const indexHtml = Bun.file(join(DIST, "index.html"));

  const server = serve({
    port,
    hostname: "0.0.0.0",
    async fetch(req) {
      const { pathname } = new URL(req.url);

      if (pathname !== "/") {
        const filePath = join(DIST, pathname);
        if (!filePath.startsWith(DIST)) {
          return new Response("Not found", { status: 404 });
        }
        const file = Bun.file(filePath);
        if (await file.exists()) {
          const isHashed = /[-\.][a-z0-9]{8,}\.\w+$/.test(pathname);
          return new Response(file, {
            headers: { "Cache-Control": isHashed ? IMMUTABLE : NO_CACHE },
          });
        }
      }

      // SPA fallback
      return new Response(indexHtml, {
        headers: {
          "Content-Type": "text/html;charset=utf-8",
          "Cache-Control": NO_CACHE,
        },
      });
    },
  });

  console.log(`Server running at ${server.url}`);
} else {
  const index = (await import("./index.html")).default;

  const server = serve({
    port,
    hostname: "0.0.0.0",
    routes: {
      "/*": index,
    },
    development: {
      hmr: true,
      console: true,
    },
  });

  console.log(`Server running at ${server.url}`);
}
