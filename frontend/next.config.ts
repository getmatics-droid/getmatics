import type { NextConfig } from "next";

// Built as static files (out/) and served by the FastAPI app service, so the portal
// and its API share one origin and the session cookie needs no CORS.
// In `npm run dev`, /api and /auth are proxied to the API on port 8000.
const isDev = process.env.NODE_ENV === "development";
const apiOrigin = process.env.API_ORIGIN ?? "http://localhost:8000";

const config: NextConfig = {
  output: isDev ? undefined : "export",
  trailingSlash: true,
  images: { unoptimized: true },
  ...(isDev && {
    async rewrites() {
      return [
        { source: "/api/:path*", destination: `${apiOrigin}/api/:path*` },
        { source: "/auth/:path*", destination: `${apiOrigin}/auth/:path*` },
      ];
    },
  }),
};

export default config;
