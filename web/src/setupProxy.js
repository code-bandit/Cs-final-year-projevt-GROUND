// Development server: /api/* goes to the ASP.NET Core backend (prefix removed), so the sign-in
// cookie stays same-origin. CRA loads this file automatically.
const { createProxyMiddleware } = require("http-proxy-middleware");

module.exports = function (app) {
  app.use(
    "/api",
    createProxyMiddleware({
      target: process.env.GROUND_API || "http://127.0.0.1:5080",
      changeOrigin: true,
      pathRewrite: { "^/api": "" },
    }),
  );
};
