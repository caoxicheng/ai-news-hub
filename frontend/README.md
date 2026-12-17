# H5 前端

React 工程将在前端开发阶段初始化。生产构建需输出到本目录的 `dist/`，入口为 `dist/index.html`。浏览器使用同源相对路径 `/api/v1/`、`/uploads/` 和 `/images/`。前端无需知道 Docker 内部服务名或数据库凭据。

部署预览使用单独的 `deploy/preview/`，避免预览页进入正式构建。
