import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  // API routes read these files with fs. On Vercel, serverless functions only
  // contain files Next.js can trace, so list them explicitly.
  outputFileTracingIncludes: {
    "/api/live": ["./public/data/live.json"],
    "/api/route": ["./public/data/crossings.json"],
  },
};

export default nextConfig;
