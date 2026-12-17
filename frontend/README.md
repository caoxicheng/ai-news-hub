# AI 掘金头条 H5

前端使用 React 18、TypeScript、Vite、React Router、Ant Design Mobile 和 CSS Modules。接口层使用 Axios，会话状态放在 Zustand 内存中，TanStack Query 管理分页及按用户隔离的服务端数据。

## 本地运行

在项目根目录启动 MySQL、Redis 和后端。开发库首次使用前，按[项目说明](../README.md)准备本地配置、执行迁移并导入模拟新闻。前端使用 Node.js 22.22 和 pnpm 10，在本目录运行以下命令。

```sh
pnpm install --frozen-lockfile
pnpm dev
```

打开 [H5 首页](http://localhost:5173/)。本地代理将同源的 `/api` 和 `/uploads` 请求转发到 `127.0.0.1:8000`，`/images` 由 Vite 的 public 目录提供。开发代理保留浏览器 Origin，后端可信来源需要包含 `http://localhost:5173`。本地使用同一个主机名，避免 Cookie 在 localhost 和 127.0.0.1 之间丢失。

## 页面和会话

- [首页与热点](src/Feed.tsx)支持切换分类、标题搜索、下拉刷新和触底分页。分类与关键词写入 URL，列表滚动位置按分类和关键词保存。
- [新闻详情](src/Article.tsx)展示 Markdown 正文、图片和相关推荐。正文请求成功后每次进入只上报一次浏览，游客登录后可继续收藏。
- [账号与设置](src/Account.tsx)包含注册、登录、昵称、头像、改密、退出和两个开关。[个人列表](src/Personal.tsx)提供收藏、历史、站内消息管理。
- [请求层](src/api.ts)仅在内存中保存访问令牌。浏览器负责 HttpOnly 刷新 Cookie。启动时调用刷新接口，无登录凭证时的 400/10003 是预期游客分支。使用 Web Locks 协调支持该能力的浏览器标签页，BroadcastChannel 同步登录或退出。刷新失败不会自动连续重试。
- 登录、刷新、退出和改密携带 `X-CSRF-Protection: 1`。请勿把数据库密码、JWT 密钥等放入前端构建变量。当前前端使用同源路径，API 迁往独立主机时优先调整代理上游。

## 检查和构建

```sh
pnpm check
pnpm build
pnpm preview
```

预览和开发服务器都使用 5173，二者应分开运行。正式构建输出到 `frontend/dist/`，生产 Nginx 需保留 SPA 深链接回退。见[部署说明](../docs/deployment.md)。
