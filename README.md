# AI掘金头条

面向 H5 的新闻阅读练习项目。游客可以浏览本地模拟新闻，登录后可以收藏、管理历史、阅读站内通知和设置个人偏好。

**后端 0.1.0** 已实现首版 [29 个业务接口](docs/api.md)，覆盖认证、个人资料、新闻、收藏、浏览历史、站内消息和用户设置。另提供应用存活检查、MySQL 和 Redis 异步连接检查。首版 Alembic 迁移已覆盖 7 张业务表。AI 问答安排在第二阶段。

## React H5

在后端启动后，进入 `frontend` 运行 `pnpm install --frozen-lockfile` 和 `pnpm dev`，访问 [本地首页](http://localhost:5173/)。[前端说明](frontend/README.md)介绍页面、登录态和构建流程。[验收记录](docs/acceptance.md)列出接口、部署及浏览器检查范围。

## 用户注册

启动 MySQL、Redis 和后端，确认迁移到最新版本。打开 [Swagger](http://127.0.0.1:8000/docs)，选择 `POST /api/v1/auth/register`，只提交 `username` 和 `password`。用户名为 4～20 位 ASCII 字母、数字、下划线，密码为 15～128 个字符。请使用独立的测试密码。Swagger 的成功请求会在当前库创建真实账号。

成功返回 HTTP 201、业务码 0 和基础用户信息，不自动登录。重复用户名返回 409/20001，校验失败返回 422/40001。每个来源 IP 默认 60 秒内允许 10 次注册请求，含参数校验失败的请求。可用 `AI_NEWS_REGISTER_LIMIT` 调整。超过限制返回 429/40004 和 Retry-After 秒数，Redis 不可用时返回 503。

按调用顺序阅读 [路由](backend/app/api/auth.py)、[输入输出模型](backend/app/schemas/auth.py)、[注册事务](backend/app/services/registration.py)和[数据库操作](backend/app/repositories/users.py)。数据库的用户名唯一索引处理并发重名，用户、默认设置和欢迎消息在同一事务提交。

在 backend 目录运行 `uv run python -m pytest tests/mysql_registration.py -q` 可用 Docker 临时启动 MySQL 和 Redis，在独立测试库执行迁移，覆盖正常注册、并发重名、三表回滚、登录、限流和会话清理。测试结束后回收容器。

## 用户登录

使用已注册的测试账号向 `POST /api/v1/auth/login` 提交 JSON，字段为 `username` 和 `password`。用户名忽略大小写，密码保留首尾空格。浏览器自动发送 Origin，前端需设置 `X-CSRF-Protection: 1`。用 API 客户端测试时需同时指定这两个头，例如 `Origin: http://localhost:5173`。默认配置下，从 8000 端口的 Swagger 直接登录会返回 403。

[登录服务](backend/app/services/login.py) 验证密码后建立独立 Redis 会话，准备令牌，再核对账号状态和认证版本并更新最近登录时间。成功返回 HTTP 200，Access Token 最长有效 30 分钟，后续请求使用 `Authorization: Bearer <access_token>`。刷新令牌仅通过 HttpOnly Cookie 下发，会话期限 7 天。

## 刷新令牌

在同一浏览器、同一 API 主机登录后，调用 `POST /api/v1/auth/refresh`。无需请求体或有效的 Access Token。浏览器发送 `refresh_token` Cookie 和 Origin，前端设置 `X-CSRF-Protection: 1`，跨域请求开启凭证。使用本地 Swagger 时需将其来源加入可信列表，确认浏览器已保存并发送 Cookie。

[刷新服务](backend/app/services/refresh.py) 核对 Redis 会话与 MySQL 账号状态、认证版本，再原子轮换刷新凭证。成功后用响应中的 `data.access_token` 替换内存中的令牌，浏览器负责更新 Cookie。会话仍在首次登录后第七天到期。

同一会话只发起一次刷新，其他并发请求等待此次结果。重复提交已使用的刷新凭证会撤销该会话。缺失、失效或版本不匹配返回 400/10003，禁用账号返回 403/10005。503 表示服务暂时不可用。

账号不存在、密码错误和账号禁用统一返回 400/10006。通过参数校验的登录请求按 IP 和小写用户名分别计数，成功也计入。每 60 秒默认每个 IP 最多 30 次、每个账号最多 10 次，可分别配置 `AI_NEWS_LOGIN_IP_LIMIT` 和 `AI_NEWS_LOGIN_ACCOUNT_LIMIT`。超限返回 429 和 Retry-After，Redis 不可用返回 503。

## 退出登录

调用 `POST /api/v1/auth/logout`，沿用刷新的 Cookie、可信 Origin 和 `X-CSRF-Protection: 1`。无需请求体或有效的 Access Token。后端按刷新凭证撤销对应的 Redis 会话，再清除同路径 Cookie，其他会话继续有效。重复退出返回 HTTP 200、业务码 0 和 `data: null`。

前端退出时清除内存中的 Access Token，停止自动刷新。若返回 503/50001，后端未确认撤销，保留 Cookie 供重试。没有 Cookie 时接口仍返回成功，但无法仅凭 Authorization 定位并撤销会话。

## 获取当前登录用户信息

在 [Swagger](http://127.0.0.1:8000/docs) 登录后，复制响应中的 `data.access_token`，点击 Authorize 并只粘贴令牌值。调用 `GET /api/v1/users/me`，Swagger 会添加 `Authorization: Bearer <access_token>`。无需传入用户 ID，单独携带刷新 Cookie 不能访问该接口。

[用户路由](backend/app/api/users.py) 通过 `Depends(get_current_user)` 获取认证身份，再用同一数据库会话读取本人资料。响应仅包含 id、username、nickname、avatar、email、phone、created_at 和 last_login_at。未设置的可选字段返回 null，时间使用 UTC。退出后再次使用原访问令牌会返回 401/10007。

## 修改个人资料

在 Swagger 完成 Bearer 授权后调用 `PATCH /api/v1/users/me`，提交 `{"nickname":"掘金读者 😊"}`。昵称去除首尾空白后须为 1～30 个字符，允许重名。空对象、空值和额外字段（如 username、id、status）均返回 422/40001。昵称不会改变登录用户名。

成功时返回与 `GET /api/v1/users/me` 相同结构的完整资料。[资料服务](backend/app/services/users.py) 复用认证查询开启的事务，按用户 ID、启用状态和认证版本更新昵称，回读资料后提交。回读失败时，未提交的修改随请求会话关闭而回滚。

## 上传与替换头像

在 Swagger 中完成 Bearer 授权，打开 `PUT /api/v1/users/me/avatar`，点击 Try it out，选择一个文件后执行。前端用 FormData 的 `file` 字段提交单个文件，由浏览器填写 multipart 边界。只支持静态 JPEG、PNG、WebP，文件最多 5 MiB，宽×高最多 1600 万像素。默认每个账号每 60 秒可请求 5 次，失败也计数，可用 `AI_NEWS_AVATAR_LIMIT` 调整。

成功返回 `data.avatar`，例如 `/uploads/avatars/0123456789abcdef0123456789abcdef.webp`。开发时可将返回路径拼到 `http://127.0.0.1:8000` 后查看。头像可公开访问。FastAPI 本地提供静态访问，生产 Nginx 从共享卷读取。跨域部署时用实际提供头像的站点作为地址前缀。

[头像服务](backend/app/services/avatars.py) 按内容验证图片，校正方向、居中裁剪、去除元数据，只保存 256×256 WebP 到 `backend/uploads/avatars/`。MySQL 只记录相对路径。新图落盘后锁定用户行，确认账号状态与认证版本再更新。提交后删除无引用旧图，遇到提交结果不明时先核实引用，无法核实时保留文件。上传超时或返回 503 后先查询本人资料确认结果。清理失败或进程异常退出可能留下无引用文件。

## 修改密码

使用测试账号登录并在 Swagger 完成 Bearer 授权，调用 `PUT /api/v1/users/me/password`。请求体只接受 `old_password` 和 `new_password`。带上 `X-CSRF-Protection: 1`，浏览器发送可信 Origin。新密码沿用注册规则，15～128 个字符，保留首尾空格。原密码错误返回 400/20002，新旧相同返回 422/20006。每账号每 60 秒默认允许 5 次通过参数校验的改密请求，使用 `AI_NEWS_PASSWORD_CHANGE_LIMIT` 调整。

[改密服务](backend/app/services/password_change.py) 在同一事务内更新密码哈希、递增认证版本、写入安全提醒。成功返回 HTTP 200 和 `data: null`，清除刷新 Cookie。客户端清除内存令牌并重新登录。Redis 旧会话清理失败时记录警告，旧凭证仍会被 MySQL 版本校验拒绝。请求超时后先确认登录状态，避免盲目重复提交。

## 新闻分类

直接访问 [GET /api/v1/categories](http://127.0.0.1:8000/api/v1/categories)，无需登录。每项只返回数字 id 和 name，按 sort_order、id 升序排列。只展示启用分类，没有可用分类时返回空数组。推荐和热点由前端单独显示。

[分类服务](backend/app/services/categories.py) 优先读取 Redis 的 `news:categories`，未命中或格式异常时查询 MySQL，并将结果（包括空数组）缓存 24 小时。命中不会续期。Redis 读写故障不阻断分类查询。修改分类后需使该键失效，直接改库而未清缓存可能看到旧列表。种子导入会自动清理该键。

在项目根目录可以只读检查缓存内容和剩余秒数。

```bash
docker compose exec redis redis-cli GET news:categories
docker compose exec redis redis-cli TTL news:categories
```

## 新闻列表

游客可直接访问[推荐首屏](http://127.0.0.1:8000/api/v1/news)、[人工智能频道](http://127.0.0.1:8000/api/v1/news?category_id=102)或[频道内搜索 AI](http://127.0.0.1:8000/api/v1/news?category_id=102&keyword=AI)。标题搜索按字面匹配，去除首尾空格后限 1～50 字符。不存在或禁用的正整数分类 ID 返回 404/30002。

`page_size` 默认 10，范围 1～50。首次省略 `cursor`。当 `data.has_more` 为 true 时，保留当前筛选条件，把 `data.next_cursor` 作为下次请求的 `cursor`。更换关键词或分类后从首屏重新请求。游标无效或筛选不匹配时返回 400/40005。[列表查询](backend/app/repositories/news.py) 只选取列表字段，按发布时间和 ID 双降序，多取一条判断是否还有下一页。

[列表服务](backend/app/services/news.py) 仅对无搜索词、无游标、每页 10 条的推荐或分类首屏缓存 300 秒。命中后仍查询 MySQL 核对可见记录的 ID、分类和发布时间，防止显示下架或禁用内容。标题、摘要、封面或阅读量可能在缓存期内短暂滞后。修改新闻后应使对应缓存失效。

在 backend 目录执行 `uv run --locked python -m pytest -q tests/test_news.py tests/mysql_news.py` 可使用隔离容器验证筛选、翻页与缓存。

## 热点新闻

游客可直接访问 [GET /api/v1/news/hot](http://127.0.0.1:8000/api/v1/news/hot)。无需参数，`data` 为新闻列表项数组，最多 20 条，按累计阅读量、新闻 ID 双降序排列。只展示启用分类中的已发布新闻，列表不含正文。

Redis 使用 `news:hot` 缓存 300 秒。命中时仅按榜上 ID 查询可见性和所属分类。若有新闻下架或分类被禁用，会重新排序补位。浏览量变化和新上榜的新闻可能延迟 5 分钟显示。Redis 读写失败时直接使用 MySQL 结果。导入模拟数据时会清除此缓存。

## 新闻详情

访问[示例新闻](http://127.0.0.1:8000/api/v1/news/10001) 或调用 `GET /api/v1/news/{news_id}`。响应在列表字段上增加 Markdown 正文 `content` 和收藏状态 `is_favorited`。游客默认未收藏，登录后携带有效的 Bearer 令牌查询本人收藏。显式提交无效凭证会返回认证错误。不存在或已下架的新闻返回 404/30001，禁用分类下的已发布新闻仍可通过链接访问。

Redis 的 `news:detail:{news_id}` 缓存公共正文和稳定字段 30 分钟。命中后仍核对 MySQL 的发布状态与当前阅读量，登录用户单独查询收藏记录。完整响应设置 `Cache-Control: private, no-store`。读取详情不会增加阅读量或写入历史，浏览上报另行处理。

## 相关推荐

游客可访问[新闻 10001 的相关推荐](http://127.0.0.1:8000/api/v1/news/10001/related)。调用 `GET /api/v1/news/{news_id}/related` 获取同分类最新 5 条已发布新闻，按发布时间和 ID 双降序排列，排除原文。返回的 `data` 是列表项数组，不包含正文和个人收藏状态。原文不存在或下架返回 404/30001。分类禁用或无其他候选时返回空数组，前端可隐藏推荐区域。

Redis 使用 `news:related:{news_id}` 缓存 15 分钟。命中时仍会核对原文状态及当前候选的 ID、分类和发布时间。若候选下架或排序变化，重新获取列表。阅读量等字段在缓存期内可能短暂滞后。

## 浏览上报

正文成功展示后调用一次 `POST /api/v1/news/{news_id}/views`，无需请求体。成功返回 HTTP 200、业务码 0 和 `data: null`。游客不发 Authorization，登录用户携带 Bearer 令牌。每次成功请求都会增加阅读量。预取、组件重新渲染、窗口重新聚焦及正文加载失败时不要上报。超时后不要自动重试，避免重复计数。上报失败不应阻断阅读。

[上报服务](backend/app/services/views.py) 对已发布新闻原子递增总阅读量。登录用户开启历史记录时，在同一事务中按用户和新闻更新一条个人历史，保留首次浏览时间。关闭开关后原有历史保留，停止新增和更新。新闻已下架或不存在返回 404/30001。详情下一次读取可见最新计数，公共列表按原有缓存期限更新。

默认每 60 秒允许 60 次上报请求，可通过 `AI_NEWS_VIEW_LIMIT` 调整。游客按来源 IP、登录用户按账号分别计数。超限返回 429/40004，Redis 无法执行限流时返回 503/50001。Swagger 执行会写入实际开发库。隔离测试可在 backend 目录运行 `uv run --locked python -m pytest -q tests/mysql_news.py tests/test_news.py -k 'view or report'`。

## 收藏新闻

完成 Bearer 授权后，向 `PUT /api/v1/users/me/favorites/10001` 发送无请求体的请求。用户 ID 来自登录身份。首次收藏返回 201 和 `Location: /api/v1/users/me/favorites/10001`，重复收藏返回 200，保留首次收藏时间。成功时 `data` 包含字符串 news_id、is_favorited 和 UTC 时间 favorited_at。没有凭证时返回 401/10001，新闻不存在或下架时返回 404/30001。

[收藏服务](backend/app/services/favorites.py) 先以共享锁核对发布状态，再插入收藏。仅在 MySQL 报告联合唯一索引 `uk_favorites_user_news` 冲突时，才在回滚后查询已有记录。收藏不写站内消息，也不改变新闻总阅读量。可在同一账号下请求新闻详情确认 `is_favorited`，游客仍为 false。Swagger 操作会在实际开发库新增记录。

## 取消收藏

使用同一账号的 Bearer 令牌调用 `DELETE /api/v1/users/me/favorites/10001`，无需请求体。只删除本人对指定新闻的收藏关系，不影响新闻、浏览历史和其他账号的收藏。新闻已下架、不存在、从未收藏或重复取消时均返回 HTTP 200，示例如下。

```json
{"code":0,"message":"取消收藏成功","data":{"news_id":"10001","is_favorited":false,"favorited_at":null}}
```

再次收藏已发布新闻时创建新的记录，按重新收藏的时间排序。Swagger 操作会修改当前账号的实际收藏。可在 backend 目录执行 `uv run --locked python -m pytest -q tests/mysql_news.py -k cancel`，用临时容器验证账号隔离、并发取消和失败回滚。

## 我的收藏列表

登录后携带 Bearer 令牌请求 `GET /api/v1/users/me/favorites?page_size=10`。每页 1～50 条，默认 10 条。首屏省略 `cursor`。当 `data.has_more` 为 true 时，将 `data.next_cursor` 原样作为下一次请求的 `cursor`。切换账号时重新加载首屏。无效游标返回 400/40005。

列表按收藏时间、收藏记录 ID 双降序排列。每项的 `id` 是收藏记录 ID，取消收藏使用 `news_id`。已发布新闻展示列表摘要，即使分类停用也能查看。下架新闻保留收藏时间和新闻 ID，返回 `is_available=false`、`news=null`，可提示“新闻已下架”并提供移除按钮。

## 收藏数量统计

登录后携带 Bearer 令牌请求 `GET /api/v1/users/me/favorites/count`，无需传参。“我的”页面可直接读取 `data.count`，无需加载收藏列表。没有收藏时返回 0，重复收藏不增加数量。新闻下架后仍计入总数，取消收藏后扣除。

```json
{"code":0,"message":"获取成功","data":{"count":2}}
```

## 浏览历史列表

登录后携带 Bearer 令牌请求 `GET /api/v1/users/me/history?page_size=10`。默认每页 10 条，可选 1～50 条。首屏省略 `cursor`，后续将 `data.next_cursor` 原样传给 `cursor`。列表按最后浏览时间（精确到微秒）、历史记录 ID 双降序排列。再次浏览可能改变顺序，从详情返回时建议刷新首屏。

同一篇新闻只展示一条记录。`first_viewed_at` 和 `last_viewed_at` 分别表示首次和最近浏览时间。`view_count` 是本人浏览次数，`news.view_count` 是新闻总阅读量。关闭记录后仍可查看已有历史。已下架新闻保留历史，返回 `is_available=false` 和 `news=null`。

## 删除与清空浏览历史

两个接口都需要 Bearer 令牌，无需请求体，仅操作当前账号。重复调用均返回 HTTP 200，响应中的 `data` 为 `null`。

- `DELETE /api/v1/users/me/history/10001` 删除新闻 ID 为 10001 的历史。使用列表的 `news_id`。下架新闻也能移除，再次上报已发布新闻且开启记录时，个人次数从 1 开始。
- `DELETE /api/v1/users/me/history` 清空当前账号所有分页的历史。前端应先让用户确认，成功后重置列表和游标。与浏览上报并发时，结果取决于事务执行顺序。

删除操作保留收藏、新闻总阅读量及记录开关。Swagger 调用会实际删除登录账号的历史。可在 backend 目录执行 `uv run --locked python -m pytest -q tests/mysql_news.py -k history`，使用临时容器验证。

## 站内消息

以下路径均以 `/api/v1/users/me/notifications` 为前缀，需要 Bearer 令牌。写操作无需请求体，消息 ID 使用列表返回的字符串。

| 请求 | 用途 |
|---|---|
| `GET` 前缀本身 | 可传 `page_size`（默认 10，范围 1～50）和 `cursor`。按创建时间、消息 ID 倒序，预览最多 80 个字符 |
| `GET /{id}` | 读取完整纯文本正文，预加载不改变已读状态 |
| `GET /unread-count` | 读取 `data.count`。前端在 0 时隐藏角标，超过 99 时展示 99+ |
| `PATCH /{id}/read` | 正文成功展示后调用，重复请求保留首次阅读时间 |
| `PATCH /read-all` | 标记本人所有分页的未读消息，返回本次实际更新的 `data.updated_count` |
| `DELETE /{id}` | 删除本人消息。不存在或不可见时也返回成功，`data` 为 null |

读取详情或标记单条消息时，不存在和无权访问均返回 404/31001。标记或删除成功后刷新列表和未读数，避免漏掉同时到达的新消息。关闭普通通知后，已有消息仍能查看，改密安全提醒仍会生成。

Swagger 的写操作会更改当前账号的消息。可在 backend 目录执行 `uv run --locked python -m pytest -q tests/mysql_notifications.py`，在临时 MySQL 和 Redis 中验证这些接口。

## 用户设置

携带 Bearer 令牌调用 `GET /api/v1/users/me/settings`，获取当前账号的两个布尔开关。新账号默认都开启。使用 `PATCH /api/v1/users/me/settings` 修改一项或两项，响应返回更新后的完整设置。只提交发生变化的字段，避免覆盖其他设备修改的开关。

例如，单独关闭个人浏览历史时发送以下 JSON。

```json
{"history_enabled":false}
```

- `history_enabled` 控制新增或更新个人浏览历史。关闭后仍可查看、删除已有历史，新闻总阅读量照常累计。
- `notification_enabled` 控制普通站内通知。关闭后保留已有消息和未读数，改密安全提醒仍会送达。
- 开启开关不会自动补录历史或补发消息。空对象、未知字段、null、数字和字符串返回 422/40001。请求超时后重新读取设置，确认实际生效的值。

Swagger 的 PATCH 会修改当前账号的设置。在 backend 目录执行 `uv run --locked python -m pytest -q tests/mysql_settings.py` 可使用临时 MySQL 和 Redis 验证接口、并发修改与跨模块行为。

## 本地新闻模拟数据

先启动项目的 MySQL 和 Redis，完成 Alembic 迁移。在 `backend` 目录运行以下命令。

```bash
# 仅预览并检查本地插图，不连接数据库
uv run --locked python -m scripts.seed_news

# 向本地 Compose 库补齐缺失记录
uv run --locked python -m scripts.seed_news --apply
```

[导入脚本](backend/scripts/seed_news.py) 仅允许本地 3307 的 ai_news_hub 和 6380 的 Redis。默认向已开启普通通知的用户写入一条模拟站内公告，可追加 `--no-notices` 跳过。再次执行只补缺，不重置阅读量、上下架、分类开关或已读状态。预留 ID 或分类名称发生冲突时整批回滚。提交后清除本批次对应的新闻缓存，Redis 故障时恢复后重跑即可。

[80 个虚构选题](backend/scripts/news_topics.py) 按 5 种报道角度生成 400 篇 Markdown 新闻。分类 ID 为 101～108，新闻 ID 为 10001～10400。请保持选题顺序稳定。推荐、热点由查询排序生成。每类第 10、11 条同一秒发布，便于测试翻页。禁用分类和已下架数据只在隔离测试中生成。

[24 张本地 SVG 插图](frontend/public/images/news/) 供各频道复用，访问路径如 `/images/news/101-0.svg`。本地 FastAPI 在目录存在时提供静态访问，生产由前端构建产物提供。种子脚本不随 API 自动执行。

## 本地 MySQL 与 Redis

下文适用于本地开发。单机部署请单独使用 [生产部署说明](docs/deployment.md) 和 [生产编排](compose.prod.yaml)，不要将本地配置叠加到生产环境。

在项目根目录使用 [compose.yaml](compose.yaml) 管理 `ai-news-hub` 组。两个服务各有独立的数据卷。FastAPI 目前在宿主机运行，存活检查无需启动这组服务。

| 服务 | 宿主机地址 | 容器网络地址 | 本地配置 |
|---|---|---|---|
| MySQL 8.4 | 127.0.0.1:3307 | mysql:3306 | 数据库 ai_news_hub，应用用户 ai_news |
| Redis 7 | 127.0.0.1:6380 | redis:6379 | 开启 AOF，未设密码，仅供本机开发 |

首次启动前，若根目录没有 `.env`，按 [.env.example](.env.example) 填写两个不同的随机密码。Compose 和后端共用根目录 `.env` 中的 `AI_NEWS_MYSQL_PASSWORD`。应用使用普通账号，配置模型忽略管理员密码。MySQL 仅在空数据卷首次启动时初始化库和账号，修改文件不会重置已有密码。

在项目根目录启动并检查服务。

```sh
docker compose up -d --wait
docker compose ps
docker compose exec redis redis-cli ping
docker compose exec mysql mysql -u ai_news -p ai_news_hub
```

Redis 应返回 `PONG`。MySQL 提示输入密码时使用根目录 `.env` 的 `AI_NEWS_MYSQL_PASSWORD`。执行 `exit` 退出客户端。开发结束可用 `docker compose stop` 停止这组服务并保留数据。

## 启动后端

在项目根目录打开终端，使用 uv 和 Python 3.12。当前无需数据库或环境变量。

```sh
cd "backend"
uv sync --locked
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

访问 [Swagger UI](http://127.0.0.1:8000/docs)，展开 GET /health，点击 Try it out 和 Execute。预期 HTTP 200、code 为 0。也可直接打开[存活检查](http://127.0.0.1:8000/health)或 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)。根路径没有页面。终端按 Ctrl+C 停止服务。

### 验证 MySQL 异步连接

打开 [数据库检查](http://127.0.0.1:8000/health/db)。它执行 `SELECT 1`，成功时返回 HTTP 200 和业务码 0。未配置密码、连接失败或查询超时时返回 HTTP 503 和业务码 50001。应用的 [存活检查](http://127.0.0.1:8000/health) 独立运行。

1. [应用入口](backend/app/main.py) 在启动时创建异步引擎和会话工厂。每个应用进程有自己的连接池，首次查询时才连接 MySQL。应用退出时释放连接池。
2. [会话依赖](backend/app/db/session.py) 为需要数据库的请求创建 AsyncSession，处理结束后关闭会话。业务层负责事务提交，未提交的事务会随会话关闭而回滚。
3. [数据库检查路由](backend/app/api/health.py) 通过 Depends 获取会话。SQLAlchemy 管理会话和连接池，aiomysql 驱动负责与 MySQL 通信。此查询无需建表。

### 验证 Redis 异步连接

打开 [Redis 检查](http://127.0.0.1:8000/health/redis)。接口只执行 PING，正常返回 HTTP 200 和业务码 0。连接失败或超过 3 秒返回 HTTP 503 和业务码 50001。它不依赖 MySQL，也不会创建缓存键。

[Redis 客户端](backend/app/db/redis.py) 由应用启动时创建，首次执行命令时连接。每个进程共用一个客户端及其连接池，最多 20 个连接。请求通过 `Depends(get_redis)` 取得客户端，应用退出时统一关闭。开发默认连接 `127.0.0.1:6380`，生产编排通过 `AI_NEWS_REDIS_HOST` 和 `AI_NEWS_REDIS_PORT` 切换到 `redis:6379`。

新闻分类、列表首屏和热点新闻已启用旁路缓存。公共缓存不可用时回源 MySQL，登录会话无法核验时返回 503。

### 阅读 ORM 模型

先对照[数据库设计](docs/database.md)阅读 [User](backend/app/models/user.py)，再看[新闻与分类](backend/app/models/news.py)和[收藏与历史](backend/app/models/activity.py)。[公共列定义](backend/app/models/base.py)统一无符号整数和时间字段。每个新建的 MySQL 应用连接使用 UTC。

从 `app.models` 导入 `Base` 后，`Base.metadata` 包含全部 7 张表。应用启动不自动建表。可在 backend 目录运行 `uv run python -m pytest tests/test_models.py tests/test_migrations.py -q` 离线检查模型和迁移。

### 数据库迁移

在 `backend/` 下执行。迁移复用应用的 MySQL 配置。首次初始化前核对目标库，已有数据时先备份。以下命令依次预览从空库开始的完整 SQL、应用待执行的迁移、查看当前版本、检查模型差异。

```sh
uv run alembic upgrade head --sql
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

[首版迁移](backend/alembic/versions/0001_initial_schema.py) 对应版本 `0001`。Alembic 使用 `alembic_version` 记录版本。后续修改 ORM 后运行 `uv run alembic revision --autogenerate -m "描述变更"`，审查新文件的升级、降级逻辑再执行升级。重点核对重命名、CHECK、默认值和数据保留。已发布的版本保持不变。

用 `uv run alembic downgrade 0001:base --sql` 仅预览首版回滚。实际回滚会删除七张业务表和其中的数据。MySQL 迁移中途失败时先核对实际结构和版本，避免直接重试或强行标记成功。

### 统一响应和异常

普通业务路由使用 [Success[T]](backend/app/schemas/response.py) 声明返回类型。创建资源时在路由上设置 HTTP 201，成功业务码始终为 0。无结果时显式传入 `data=None`，空列表传入 `data=[]`。

业务层通过 `raise BusinessError(Error.NEWS_NOT_FOUND)` 等方式报告已知错误。[错误码表](backend/app/core/errors.py) 对应 [接口契约](docs/api.md)。限流错误传入 `retry_after` 秒数，响应头与响应体保持一致。

[全局处理器](backend/app/core/handlers.py) 为请求生成 `X-Request-ID`。参数校验仅返回字段名和提示，内部异常记录请求 ID、路由模板及异常类型。前端根据业务码分支，排障时提供响应头里的请求 ID。Swagger 和 OpenAPI 保持原格式。

本地访问一个不存在的路径即可查看真实的错误响应。更多场景见 [响应测试](backend/tests/test_responses.py)，其中的演示路由仅在测试期间注册。

### 密码哈希与验证

[密码工具](backend/app/core/passwords.py) 提供两个异步函数。注册和改密完成新密码校验后，调用 `await hash_password(password)`，只把返回的完整 Argon2id 编码保存到 `users.password_hash`。每次生成的随机盐已包含在编码中，不需要额外的盐字段。

登录时使用 `await verify_password(password, user.password_hash)`，不要裁剪空格或重新生成哈希做字符串比较。密码不匹配或编码损坏时返回 `False`。密码与哈希均不应写入日志或响应。

密码计算在工作线程中执行，当前每次使用 64 MiB，每个应用进程最多同时执行两次。注册时已校验长度并过滤部分常见弱密码、重复模式和连续序列。当前只有小型本地拒绝列表，上线前需扩充并结合目标机器的内存与响应时间复测。

在 backend 目录执行 `uv run python -m pytest tests/test_passwords.py -q`，无需启动数据库。

### JWT 访问令牌

[访问令牌工具](backend/app/core/tokens.py) 使用 PyJWT 和固定的 HS256。开发时可用 `openssl rand -hex 32` 生成独立随机密钥，在 `backend/.env` 配置 `AI_NEWS_JWT_SECRET` 后重启。不要复用数据库密码、提交密钥或将它交给前端。未配置时 `app.state.access_tokens` 为 `None`，健康检查仍可使用，没有默认签名密钥。

签发时调用 `issue`，传入用户 ID、会话 ID、认证版本与会话截止时间（Unix 秒）。返回令牌和实际有效秒数，最长 1800 秒。验证时调用 `verify`，通过后取得受签名保护的声明。令牌过期返回业务错误 10002，令牌无效返回 10004，会话截止后尝试签发返回 10007。

JWT 内容可读，不放入密码、密码哈希、手机号或刷新令牌。执行 `uv run python -m pytest tests/test_tokens.py -q` 可使用临时随机密钥独立验证。

### 路由认证依赖

[认证依赖](backend/app/dependencies/auth.py) 按 JWT、Redis 会话、MySQL 账号状态和认证版本的顺序核对身份。通过后向路由提供用户 ID 和认证版本，供写入时核对，认证版本不返回给前端。

| 路由场景 | 参数声明 | 未提交 Authorization |
|---|---|---|
| 新闻列表 | 无需认证依赖 | 正常访问 |
| 新闻详情、浏览上报 | `user: Annotated[AuthenticatedUser \| None, Depends(get_optional_user)]` | 返回 None，可走游客流程 |
| 收藏、个人资料 | `user: Annotated[AuthenticatedUser, Depends(get_current_user)]` | 401 / 10001 |

两种认证依赖都会拒绝无效凭证。个人数据查询只使用认证所得的用户 ID。认证与业务层共享请求级数据库会话，身份查询可能已经隐式开启事务，业务层负责提交或回滚，避免重复开启事务。

在 backend 目录执行 `uv run python -m pytest tests/test_auth.py -q`。测试路由只注册到测试应用，用临时密钥签发 JWT，模拟 Redis 与 MySQL 返回值。

### 刷新令牌与 Cookie

访问令牌由前端保存在内存中，通过 Bearer 请求头发送。刷新凭证由 `new_refresh_token()` 生成，使用 32 字节随机数。仅将 `refresh_digest()` 得到的 SHA-256 摘要用于 Redis 映射。不要把原始刷新凭证放入 JSON、日志或本地存储。

[Cookie 工具](backend/app/api/refresh_cookie.py) 写入和清除时均使用 `/api/v1/auth` 路径，启用 HttpOnly、SameSite=Lax，省略 Domain。轮换时必须传入首次登录时确定的绝对截止时间。刷新不会延长七天期限。

默认启用 Secure，生产 Compose 强制开启。仅用本机 HTTP 测试时可在 `backend/.env` 显式配置 `AI_NEWS_COOKIE_SECURE=false` 并重启。用 `uv run python -m pytest tests/test_refresh_cookie.py -q` 可独立测试 HTTPS、路径和清除行为。测试中的 Cookie 签发和探测路由不对外提供。

### Redis 会话管理

[SessionStore](backend/app/services/sessions.py) 已挂载到 `app.state.sessions`。登录通过 `create` 创建独立会话，访问时先验 JWT，再用 `validate_access` 核对会话。刷新先用 `for_refresh` 定位会话，调用方核对 MySQL 账号和认证版本后才能调用 `rotate`。退出调用 `logout`，改密提交后调用 `revoke_older_versions` 清理旧版本。

刷新令牌只能使用一次。并发刷新时至多一次轮换成功，重复使用会撤销该设备会话。前端需合并并发刷新，不能对结果未知的刷新请求自动重试。

在 backend 目录运行 `uv run python -m pytest tests/redis_sessions.py -q` 可单独验证并发轮换、设备隔离和过期。需要 Docker，测试自动启动一个临时 Redis 7 容器并在结束时停止，不连接开发数据库。

### Origin 与 CSRF 防护

[全局请求依赖](backend/app/dependencies/csrf.py) 校验登录、刷新、退出和改密请求。浏览器发送的 Origin 必须精确匹配可信来源，前端还要设置 `X-CSRF-Protection: 1`。普通跨站表单无法自定义该头。默认走同源代理，跨源直连时可按[部署说明](docs/deployment.md#浏览器访问方式)开启 CORS。这项检查不替代登录认证，也不能防止同源脚本被攻破。

默认信任 `http://localhost:5173` 和 `http://127.0.0.1:5173`。开发端口变动时在 backend/.env 用 JSON 数组覆盖 `AI_NEWS_TRUSTED_ORIGINS`，重启服务。生产 Compose 默认从 SITE_DOMAIN 生成 HTTPS 来源，可显式覆盖。新增写入或清除 Cookie 的接口时同步更新 COOKIE_WRITES 和测试。联调时注意 HTTP 本地调试的 Secure 配置。

### 自动化检查

在 backend 目录运行以下检查。

```sh
uv run python -m pytest -q
uv run ruff check .
uv run ruff format --check .
```

| 文件 | 用途 |
|---|---|
| `backend/pyproject.toml` | 声明运行依赖和开发依赖，对应前端 package.json 的依赖管理职责 |
| `backend/uv.lock` | 锁定解析结果，类似 pnpm-lock.yaml |
| `backend/.python-version` | 指定项目 Python 3.12 |
| `backend/.venv/` | 本机隔离环境。IDE 解释器选其中的 bin/python，使用 uv run 无需手动激活 |
| `backend/app/main.py` | app.main 指向此模块，冒号后的 app 是 FastAPI 实例 |
| `backend/tests/test_main.py` | 验证存活响应和 OpenAPI 路径 |

## 后端分层与配置

从一次 `GET /health` 请求看各文件的职责。

1. 启动时，[配置模块](backend/app/core/config.py) 读取并校验配置。[应用入口](backend/app/main.py) 调用 `create_app` 创建应用并注册路由。
2. 收到请求时，[健康检查路由](backend/app/api/health.py) 处理请求，返回 [HealthResponse](backend/app/schemas/health.py) 定义的响应。
3. 存活检查不访问外部服务。后续有业务规则时再添加 services，有数据库读写时再添加 repositories。

### 本地配置练习

在 `backend/` 下可参考 [.env.example](backend/.env.example) 新建 `.env`。模板只列出可配置项，不参与运行时加载。同一项配置按进程环境变量、`backend/.env`、根目录 `.env`、代码默认值的顺序取值。配置文件路径由配置模块定位，与启动目录无关。

按默认开发环境启动时，根目录 `.env` 存放两个 MySQL 密码，后端只使用普通账号密码。`backend/.env` 只需保存独立的 `AI_NEWS_JWT_SECRET`，其余配置按需覆盖。不要用模板覆盖已有密钥。

| 配置项 | 默认值 | 作用 |
|---|---|---|
| `AI_NEWS_APP_NAME` | AI掘金头条 | Swagger 页面标题，不能为空或全为空格 |
| `AI_NEWS_DEBUG` | false | 控制 FastAPI 调试信息，仅限本机调试时开启。代码热重载由启动参数 `--reload` 控制 |

试着在 `backend/.env` 写入 `AI_NEWS_APP_NAME=本地新闻站`，手动重启后端，刷新 Swagger 查看标题变化。若填入 `AI_NEWS_DEBUG=maybe`，应用会在启动时报告校验错误。改回 `false` 后再启动。

本机配置文件已由 `.gitignore` 排除。示例文件只保留可公开的配置值。

## 文档导航

| 要解决的问题 | 文档 |
|---|---|
| 如何配置域名、证书、生产服务并验收？ | [生产部署](docs/deployment.md) |
| 哪些页面需要登录？第一版验收什么？ | [产品需求](docs/requirements.md) |
| 请求经过哪些模块？会话、事务和缓存如何协作？ | [系统架构](docs/architecture.md) |
| 字段、索引、外键和数据生命周期如何定义？ | [数据库设计](docs/database.md) |
| H5 发什么请求，如何解析响应和错误？ | [接口契约](docs/api.md) |
| 如何验证异常、并发和前端交互？ | [测试场景](docs/test-cases.md) |

## 工程结构

同一项目根目录下，`docs/` 保存设计文档，`backend/` 用 uv 管理 Python 依赖。`frontend/` 用 pnpm 管理 React 应用。Compose 管理 MySQL 和 Redis，后端已接入两项服务。

建议先打通注册 → 登录 → 查询设置，验证身份和事务边界。再导入模拟新闻，打通详情 → 浏览上报 → 收藏 → 个人中心。最后验证多设备退出、缓存失效和并发写入。
