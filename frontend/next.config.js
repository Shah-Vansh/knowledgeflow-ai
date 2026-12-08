const fs = require("fs");
const path = require("path");

// The project keeps ONE .env file, at the repository root, shared with the backend.
// Next.js only reads .env files inside frontend/, so the public (NEXT_PUBLIC_*) keys
// are copied from the root file here. Only NEXT_PUBLIC_* keys are taken: backend
// secrets in the same file never enter the frontend process. A variable that is
// already set in the real environment (CI, hosting) wins over the file.
function loadPublicEnvFromRoot() {
  const file = path.resolve(__dirname, "..", ".env");
  if (!fs.existsSync(file)) return;
  for (const raw of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq === -1) continue;
    const key = line.slice(0, eq).trim();
    if (!key.startsWith("NEXT_PUBLIC_") || process.env[key] !== undefined) continue;
    let value = line.slice(eq + 1).trim();
    const quoted = value.match(/^(["'])(.*)\1$/);
    if (quoted) value = quoted[2];
    else value = value.replace(/\s+#.*$/, "");
    process.env[key] = value;
  }
}

loadPublicEnvFromRoot();

// Security headers for every page. The API sets its own on API responses.
// script-src needs 'unsafe-inline' for Next.js's inline hydration data and the theme
// script ('unsafe-eval' only in development, for hot reload). connect-src allows only
// this site and the API, so injected code could not send data anywhere else.
function securityHeaders() {
  const dev = process.env.NODE_ENV !== "production";
  const api = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src 'self' ${api}${dev ? " ws: wss:" : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  return [
    { key: "Content-Security-Policy", value: csp },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "no-referrer" },
    { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  ];
}

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders() }];
  },
};

module.exports = nextConfig;
