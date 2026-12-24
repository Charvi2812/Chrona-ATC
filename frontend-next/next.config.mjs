/** @type {import('next').NextConfig} */
if (process.env.VERCEL && !/^https:\/\/[a-z0-9.-]+$/.test(process.env.FASTAPI_URL || '')) throw new Error('Set FASTAPI_URL to the HTTPS API origin');
const nextConfig = {
  env: { NEXT_PUBLIC_API_ORIGIN: process.env.FASTAPI_URL?.startsWith('https://') ? new URL(process.env.FASTAPI_URL).origin : '' },
  distDir: process.env.CHRONA_BUILD_CHECK ? '.next-check' : '.next', devIndicators: false, outputFileTracingRoot: process.cwd() };
export default nextConfig;
