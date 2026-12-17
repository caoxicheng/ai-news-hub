# H5 前端

React 工程将在前端开发阶段初始化。生产构建需输出到本目录的 `dist/`，入口为 `dist/index.html`。浏览器使用同源相对路径 `/api/v1/`、`/uploads/` 和 `/images/`。前端无需知道 Docker 内部服务名或数据库凭据。

部署预览使用单独的 `deploy/preview/`，避免预览页进入正式构建。

本地跨域联调时，前端用 `http://localhost:5173`，API 用 `http://localhost:8000/api/v1`。也可以两边都使用 `127.0.0.1`，避免混用主机名影响 Cookie。后端需开启 `AI_NEWS_CORS_ENABLED`，并将前端来源列入 `AI_NEWS_TRUSTED_ORIGINS`。使用 fetch 时设置 `credentials: "include"`。

登录、刷新、退出和改密设置请求头 `X-CSRF-Protection: 1`。由浏览器管理 Origin 和刷新 Cookie，开发代理保留浏览器的 Origin。若按[部署说明](../docs/deployment.md#浏览器访问方式)启用跨域直连，为专用 Axios 实例设置 API 的 HTTPS 地址和 `withCredentials: true`。不要把认证头转发给其他站点。
