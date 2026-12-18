# AI掘金头条 · V1 HTTP 接口契约

[文档首页](../README.md) · [会话与缓存](architecture.md) · [验收场景](test-cases.md)

## 调用规则

前缀 `/api/v1`。下表列出 33 个路由，未注明请求体时不发送 Body。除头像外，请求体为 application/json。路径 ID 为正整数，BIGINT 在 JSON 中以十进制字符串传输，分类 ID 为数字。时间均为 ISO 8601 UTC，末尾 Z。布尔值严格使用 JSON true 或 false。拒绝未声明的写入字段。

| 模式 | 处理 |
|---|---|
| 公开 | 无需凭证 |
| 可选 | 无凭证走游客流程，显式提交无效或过期凭证时返回认证错误 |
| 登录 | Authorization 请求头使用 Bearer Access Token。所有个人资源限定当前用户 ID |
| Cookie | 浏览器携带 refresh_token。校验请求来源及 CSRF，刷新和退出不要求有效 Access Token |

所有普通业务 JSON 返回 code、message、data。成功 code=0，HTTP 默认 200，创建例外见表。失败按数字码分支，不依赖提示语。无结果的写操作返回 data=null，空列表用 []。响应附 X-Request-ID。示例为契约样本，令牌和游标为占位值。

```json
{"code":0,"message":"获取成功","data":{"count":3}}
```

```json
{"code":40001,"message":"请求参数校验失败","data":{"errors":[{"field":"history_enabled","message":"请提供布尔值"}]}}
```

### 游标分页

Query 接受可选 cursor 和 page_size（整数 1～50，默认 10）。首请求省略 cursor。Page<T> 包含 items、page_size、has_more、next_cursor，不返回 total。按主排序时间和本表主键双降序，取时间更早或时间相同且 ID 更小的记录。读取 n+1 行，超过 n 时以第 n 行生成游标。末页 has_more=false 且 next_cursor=null。

游标是 Base64URL 编码的 JSON，包含列表范围、筛选标识、原精度 UTC 时间和主键。编码不提供授权。服务端独立校验当前身份、筛选条件和字段类型，切换分类或关键词时重置。无效游标返回 40005。时间字段依次为新闻 published_at、收藏与消息 created_at、历史 last_viewed_at（保留微秒）。

```json
{"code":0,"message":"获取成功","data":{"items":[],"page_size":10,"has_more":false,"next_cursor":null}}
```

## 1. 认证

H5 默认经同源代理发送请求，也可配置可信跨域直连。登录、刷新、退出和修改密码均需携带 `X-CSRF-Protection: 1`，浏览器自动发送的 `Origin` 必须与可信来源之一完全一致。两个头都只能出现一次。来源缺失、为 null、不匹配或自定义头不合规时返回 HTTP 403、业务码 10008。注册不自动登录，不设置刷新 Cookie。认证与改密响应使用 `Cache-Control: no-store`。

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| AUTH-001 | POST /auth/register | 公开 | username、password | 201，基础用户加 created_at。注册不自动登录。重复用户名 20001 |
| AUTH-002 | POST /auth/login | 公开 | username、password | 令牌响应，设置刷新 Cookie。账号不存在、密码错、禁用统一 10006 |
| AUTH-003 | POST /auth/refresh | Cookie | 无 | 令牌响应，刷新 Cookie 轮换。失效 10003，初始化无 Cookie 时静默进入游客态 |
| AUTH-004 | POST /auth/logout | Cookie | 无 | null，撤销当前会话，清除同路径 Cookie。已退出重复调用成功，撤销服务异常 50001 |

用户名为 4～20 位 ASCII 字母、数字、下划线，统一小写。昵称初始取用户名。新密码 15～128 字符，允许中文与空格，不裁剪，拒绝常见弱密码。确认密码只在前端处理。登录验证已有密码，不套用新密码强度规则。

基础用户含 id、username、nickname、avatar（可为 null）。刷新令牌不进入 JSON。Access Token 最长 1800 秒，expires_in 为真实剩余秒数。刷新令牌随 Cookie 返回，最长 604800 秒，轮换不延长绝对截止时间。响应 Cache-Control 为 no-store。

```json
{"code":0,"message":"登录成功","data":{"access_token":"<JWT>","token_type":"Bearer","expires_in":1800,"user":{"id":"1001","username":"lindo","nickname":"lindo","avatar":null}}}
```

## 2. 用户

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| USER-001 | GET /users/me | 登录 | 无 | 完整个人资料 |
| USER-002 | PATCH /users/me | 登录 | nickname，去首尾空格后 1～30 字符 | 完整个人资料。允许重名，空值或越权字段 40001 |
| USER-003 | PUT /users/me/avatar | 登录 | multipart/form-data，单文件 file | 返回 data.avatar 相对路径。仅静态 JPEG、PNG、WebP，最多 5 MiB、1600 万像素。输出 256×256 WebP。默认每账号 5 次/分钟。错误 20003～20005 |
| USER-004 | PUT /users/me/password | 登录 | old_password、new_password | null。原密码错 20002，新旧相同 20006。改密成功后全设备重新登录并清除 Cookie |

完整个人资料为基础用户加 email、phone、created_at、last_login_at。邮箱、手机和最后登录时间可为空。内部密码哈希、状态、认证版本不返回。头像替换及改密超时后先重新确认状态。

## 3. 新闻

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| NEWS-001 | GET /categories | 公开 | 无 | 分类数组，每项为 id、name。只含启用项，sort_order 和 id 升序 |
| NEWS-002 | GET /news | 公开 | 分页，可选 category_id、keyword | Page<NewsListItem>，无条件为推荐。无效或禁用分类 30002 |
| NEWS-003 | GET /news/hot | 公开 | 无 | NewsListItem 数组，view_count、id 双降序，最多 20 条 |
| NEWS-004 | GET /news/{news_id} | 可选 | 路径新闻 ID | NewsListItem 加 content、is_favorited。游客为 false。不存在或下架 30001。读取不计数 |
| NEWS-005 | GET /news/{news_id}/related | 公开 | 路径新闻 ID | NewsListItem 数组，同类最新 5 条，排除自身。当前新闻失效 30001，分类禁用返回 [] |
| NEWS-006 | POST /news/{news_id}/views | 可选 | 路径新闻 ID | null。重新校验已发布，失败 30001。成功计一次 PV，按设置写个人历史。默认每分钟 60 次，游客按 IP、登录用户按账号。结果不明不重试 |

category_id 是正整数。keyword 去除首尾空格后 1～50 字符，按标题字面包含匹配，可组合筛选。公开列表只展示启用分类的已发布新闻。分类禁用后仍可打开已发布原文。NewsListItem 如下，summary 可空，cover_images 长度为 0、1、3。详情正文为 Markdown。

```json
{"id":"101","category_id":2,"title":"人工智能产业发展报告","summary":null,"cover_images":[],"source":"模拟资讯","view_count":21,"published_at":"2026-12-15T10:00:00Z"}
```

## 4. 收藏

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| FAV-001 | PUT /users/me/favorites/{news_id} | 登录 | 路径新闻 ID | 收藏状态。首次 201，Location 为该资源完整路径，重复 200，时间不变。失效新闻 30001 |
| FAV-002 | DELETE /users/me/favorites/{news_id} | 登录 | 路径新闻 ID | 收藏状态，false 和 null。下架、重复取消均成功 |
| FAV-003 | GET /users/me/favorites | 登录 | 分页 | Page<FavoriteItem>，按收藏时间倒序 |
| FAV-004 | GET /users/me/favorites/count | 登录 | 无 | count 非负整数，含失效记录 |

收藏状态含 news_id、is_favorited、favorited_at。FavoriteItem 含收藏记录 id、news_id、favorited_at、is_available、news。news 复用 NewsListItem，失效时为 null，外层保留 news_id 供移除。历史使用相同失效规则。

## 5. 浏览历史

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| HIS-001 | GET /users/me/history | 登录 | 分页 | Page<BrowsingHistoryItem>，关闭记录后仍可访问 |
| HIS-002 | DELETE /users/me/history/{news_id} | 登录 | 路径新闻 ID | null，重复删除成功。再次浏览从 1 开始 |
| HIS-003 | DELETE /users/me/history | 登录 | 无 | null，仅清空当前用户。与上报并发时按实际事务顺序生效 |

历史由 NEWS-006 创建。first_viewed_at 映射 created_at，外层 view_count 为个人次数，内层为新闻总量。删除不影响总量、收藏或设置。

```json
{"id":"501","news_id":"101","view_count":3,"first_viewed_at":"2026-12-10T01:00:00.000000Z","last_viewed_at":"2026-12-16T06:30:00.123456Z","is_available":false,"news":null}
```

## 6. 站内消息

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| NOT-001 | GET /users/me/notifications | 登录 | 分页 | Page<NotificationListItem>，已读不改变排序 |
| NOT-002 | GET /users/me/notifications/{id} | 登录 | 消息 ID | 详情，缺失或不可见 31001。预加载不标记已读 |
| NOT-003 | GET /users/me/notifications/unread-count | 登录 | 无 | count 为当前用户 read_at 为空的记录数 |
| NOT-004 | PATCH /users/me/notifications/{id}/read | 登录 | 消息 ID，无 Body | id、is_read、read_at。重复调用保留首次时间。缺失或不可见 31001 |
| NOT-005 | PATCH /users/me/notifications/read-all | 登录 | 无 | updated_count 为实际修改行数。仅更新本人未读消息，之后重新查询角标 |
| NOT-006 | DELETE /users/me/notifications/{id} | 登录 | 消息 ID | null。只删本人记录。已删除或不可见均成功且无修改 |

列表项包含 id、type（1 系统、2 安全、3 互动预留）、title、preview（前 80 字符）、is_read、read_at（可空）、created_at。详情用完整纯文本 content 替换 preview。正文展示后才调用 NOT-004。固定路径 hot、unread-count 等先于对应动态路径匹配。

## 7. 设置

| ID | 方法与路径 | 模式 | 输入 | 成功 data 与业务规则 |
|---|---|---|---|---|
| AI-001 | GET /users/me/chats | 登录 | 无 | 最近 50 个会话 |
| AI-002 | GET /users/me/chats/{chat_id} | 登录 | 会话 ID | turns 和最近 50 轮 items |
| AI-003 | DELETE /users/me/chats/{chat_id} | 登录 | 会话 ID | null，删除本人的会话和关联问答 |
| AI-004 | POST /users/me/chats/stream | 登录 | question，可选 utc_offset_minutes（整数，-720 到 840，默认 480），续聊传 chat_id 字符串与 turns 数字 | SSE，status、point、done 或 error，按用户每分钟 10 次 |
| SET-001 | GET /users/me/settings | 登录 | 无 | 完整设置。记录异常缺失时 50000，不隐式创建 |
| SET-002 | PATCH /users/me/settings | 登录 | 两个开关中至少一个 | 更新后的完整设置。省略表示保留，拒绝 null、数字、字符串、未知字段或空对象，40001 |

两个开关默认均为 true。只写明确提供的字段，保留 false。关闭不删除旧数据，开启不补录。安全提醒始终生成。示例为单独关闭个人历史后的响应。

```json
{"code":0,"message":"设置修改成功","data":{"notification_enabled":true,"history_enabled":false}}
```

## 错误码与客户端动作

| HTTP | code | 含义及处理 |
|---|---|---|
| 401 | 10001 | 缺少访问凭证，提示登录 |
| 401 | 10002 | 访问令牌过期，合并并发刷新，成功后按重试规则恢复 |
| 400 | 10003 | 刷新凭证缺失或失效，结束会话，初始化时静默进入游客态 |
| 401 | 10004 | 访问令牌无效，移除凭证 |
| 403 | 10005 | 已登录账号禁用，退出 |
| 400 | 10006 | 用户名或密码错误，统一提示 |
| 401 | 10007 | 会话失效或认证版本改变，重新登录 |
| 403 | 10008 | 无权操作或来源校验失败 |
| 409 | 20001 | 用户名已占用 |
| 400 | 20002 | 原密码错误 |
| 413 | 20003 | 头像超过 5 MiB |
| 415 | 20004 | 头像格式不支持 |
| 422 | 20005 | 图片内容或像素数量无效 |
| 422 | 20006 | 新密码与原密码相同 |
| 404 | 30001 | 新闻不存在或已下架 |
| 404 | 30002 | 分类不存在或已禁用 |
| 404 | 31001 | 消息不存在或不可见 |
| 422 | 40001 | 字段校验失败，data.errors 数组含 field 和 message |
| 400 | 40002 | 请求格式或 JSON 语法错误 |
| 405 | 40003 | 路径存在但方法不支持，保留 Allow |
| 429 | 40004 | 请求过于频繁，Retry-After 和 data.retry_after 按秒提示 |
| 400 | 40005 | 游标不合法或范围不符，重置分页 |
| 404 | 40006 | API 路径不存在 |
| 500 | 50000 | 内部异常，按请求 ID 查日志 |
| 503 | 50001 | 关键依赖暂时不可用，允许重试，不误判会话失效 |

401 保留 WWW-Authenticate: Bearer。网络错误和代理错误可能没有 JSON。登录、注册、头像、浏览上报和改密需要限流，阈值在实现时按测试环境配置。
