/** @type {import("next").NextConfig} */
module.exports = {
  // Dev only: let the app load its scripts when opened from this computer's network address (npm run dev:lan),
  // not just from localhost. Has no effect on production builds.
  allowedDevOrigins: ["127.0.0.1", "192.168.*.*", "10.*.*.*", "172.*.*.*"],
};
