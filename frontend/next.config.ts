import type { NextConfig } from "next";

// Two builds from one codebase:
//  * normal: the browser talks to /api on this origin; Next proxies it to FastAPI (provider keys stay in backend/.env).
//  * static (NEXT_PUBLIC_STATIC=1): a serverless export for GitHub Pages / iPhone home screen. Data comes from the
//    encrypted files in public/data produced by backend/app/static_export.py; see .github/workflows/update.yml.
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";
const STATIC = process.env.NEXT_PUBLIC_STATIC === "1";
const BASE = process.env.NEXT_PUBLIC_BASE_PATH || "";

const nextConfig: NextConfig = {
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
  images: STATIC ? { unoptimized: true } : { remotePatterns: [{ protocol: "https", hostname: "a.espncdn.com" }] },
  ...(STATIC
    ? { output: "export" as const, basePath: BASE || undefined, trailingSlash: true }
    : {
        async rewrites() {
          return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
        },
      }),
};

export default nextConfig;
