import type { NextConfig } from "next";

const security = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const config: NextConfig = {
  output: "standalone",          // small self-contained server for the Docker image
  poweredByHeader: false,
  reactStrictMode: true,
  images: { unoptimized: true }, // crops/art are already sized; no sharp needed in the image
  async headers() {
    return [{ source: "/:path*", headers: security }];
  },
};

export default config;
