# AI掘金头条 · 单机部署

开发环境用 `compose.yaml`，生产环境单独用 `compose.prod.yaml`。生产项目名为 `ai-news-hub-prod`，默认使用独立的网络和数据卷。不要用开发项目名覆盖它，也不要合并两套编排。

| 服务 | 对外入口 | 持久化 |
|---|---|---|
| web | 80 跳转到 443，HTTPS 提供 H5、/api/ 和 /uploads/ | 静态目录、证书、头像只读挂载 |
| backend | 内部 backend:8000，接收来自受信网络的转发头 | /srv/backend/uploads |
| mysql | 内部 mysql:3306 | mysql_data |
| redis | 内部 redis:6379，独立数据网络 | redis_data，开启 AOF |

只有 web 发布端口。不要给 backend 直接映射公网端口，也不要把其他项目接入这两个网络。Redis 依靠网络隔离。可在服务器项目根目录验证后端到 Redis 的连接。

```sh
docker compose --env-file ".env.production" -f "compose.prod.yaml" exec backend .venv/bin/python -c "from urllib.request import urlopen; print(urlopen('http://127.0.0.1:8000/health/redis', timeout=5).read().decode())"
```

## 首次准备

1. 在单台 Linux 服务器安装 Docker Engine 和 Compose 插件，准备项目文件。将域名指向该服务器，允许访问 TCP 80 和 443。
2. 在项目根目录将 [.env.production.example](../.env.production.example) 复制为 `.env.production`。填写纯域名、两个独立的 MySQL 密码和独立的 `PROD_JWT_SECRET`，可分别用 `openssl rand -hex 32` 生成。所有后端实例使用同一生产签名密钥，更换后旧访问令牌会失效。不要复用开发凭据。限制生产配置和私钥的读取权限，避免提交或打印解析后的配置。MySQL 密码仅在空数据卷初始化时设置。
3. 将域名对应的完整证书链和私钥放在 `TLS_DIR` 下，文件名分别为 `fullchain.pem` 和 `privkey.pem`。使用实际文件或容器内可解析的链接。证书申请及续期由服务器负责。这里默认使用已有证书。
4. 在构建机进入 `frontend` 执行 `pnpm install --frozen-lockfile` 和 `pnpm build`。将完整 dist 产物上传到服务器的 `frontend/dist/`，确认有 `index.html`、`assets/`、`images/` 及根目录 SVG。也可以临时设 `WEB_ROOT=./deploy/preview` 排查代理问题。目录路径相对于项目根目录。不要把项目根目录或含有密钥的目录作为静态目录。

## 浏览器访问方式

**同源代理** 默认关闭 CORS，Nginx 把 `/api/` 和 `/health` 转发给 `BACKEND_UPSTREAM=http://backend:8000`。后端迁到另一台服务器时，可以改为可信内网地址或带有效证书的 HTTPS 地址，只写协议、主机和端口。浏览器继续访问同一域名。HTTPS 上游启用证书校验。跨主机部署还需安排内网连通、代理信任边界、头像文件共享和独立服务编排。现有单机编排仍会启动本机 backend，修改代理地址不会迁移数据或移除该服务。

**同站跨域直连** 例如页面位于 `https://www.example.com`，API 入口位于 `https://api.example.com`。在 API 入口的生产配置中使用以下设置，证书须匹配 API 域名。

```dotenv
SITE_DOMAIN=api.example.com
AI_NEWS_CORS_ENABLED=true
AI_NEWS_TRUSTED_ORIGINS='["https://www.example.com"]'
AI_NEWS_COOKIE_SAMESITE=lax
```

来源列表同时授权跨域读取和 Cookie 写操作，只列受信任的前端完整来源。浏览器直连时设置 API 地址和 `withCredentials: true`，保留 CSRF 头。网关应允许 OPTIONS 到达 FastAPI，不要重复添加 CORS 响应头。上线验收需在实际浏览器检查预检、Cookie 保存和再次发送。

**跨站直连** 若前后端属于不同站点，通常需要 `AI_NEWS_COOKIE_SAMESITE=none` 并保留 Secure。生产环境强制 Secure。浏览器仍可能阻止第三方 Cookie，优先考虑同源代理。

## 启动与验收

在项目根目录按顺序执行。配置检查只校验编排，启动前还需确认挂载文件存在。

```sh
docker compose --env-file ".env.production" -f "compose.prod.yaml" config --quiet
docker compose --env-file ".env.production" -f "compose.prod.yaml" build backend
docker compose --env-file ".env.production" -f "compose.prod.yaml" up -d --wait mysql redis
docker compose --env-file ".env.production" -f "compose.prod.yaml" run --rm --no-deps backend .venv/bin/alembic upgrade head
docker compose --env-file ".env.production" -f "compose.prod.yaml" run --rm --no-deps backend .venv/bin/alembic current
docker compose --env-file ".env.production" -f "compose.prod.yaml" up -d --wait
docker compose --env-file ".env.production" -f "compose.prod.yaml" ps
docker compose --env-file ".env.production" -f "compose.prod.yaml" exec web nginx -t
```

首次启动会创建独立数据库和普通账号。后端的健康检查通过 MySQL 只读查询和 Redis PING 后，才会启动 Nginx。用实际域名替换下方示例。

```sh
curl -I "http://news.example.com/"
curl -fsS "https://news.example.com/"
curl -fsS "https://news.example.com/health"
```

预期 HTTP 返回 308，HTTPS 首页返回静态页面，存活检查返回业务码 0。公网访问 `/health/db`、`/docs` 和 `/openapi.json` 应返回 404。业务接口路径保留 `/api/v1` 前缀。

## 更新与恢复

- 每次更新前备份 MySQL、头像卷和当前版本配置，在隔离环境验证恢复。保留上一个可用版本的应用镜像与前端文件。
- 更新应用或环境文件后重复启动与验收步骤。只更换证书内容时先执行上面的 `nginx -t`，通过后执行 `docker compose --env-file ".env.production" -f "compose.prod.yaml" exec web nginx -s reload`。
- 不要删除生产数据卷。数据库结构发生变化时，回退应用前要确认旧版本兼容当前表结构。

## 发布核对

当前支持后端存活、MySQL 和 Redis 连接检查及独立的 Alembic 迁移。每次发布只执行一次迁移，失败时停止发布并核对实际结构。发布后直接访问一条 `/news/{id}` 深链接，核对静态资源和接口。新数据库需要单独准备可发布内容。[模拟新闻导入](../README.md#本地新闻模拟数据)仅用于本地开发，不在生产发布时执行。正式对外开放前应完成业务验收、备份恢复演练和证书续期验证。
