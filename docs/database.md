# AI掘金头条 · 数据库设计

V1.0 设计稿 · 2026-12-16 · MySQL 8.4 LTS

本文供前后端联调与后续 SQLAlchemy 异步模型、Alembic 迁移设计使用。第一版覆盖新闻浏览和用户功能，使用本地模拟数据。暂不包含管理后台、AI 会话和向量检索。

## 1. 数据模型

7 张表，52 个字段，7 个外键。基础方案包含 21 个索引（7 个主键、6 个唯一索引、8 个普通索引），启用热门排序索引后共 22 个。

```mermaid
erDiagram
    USERS ||--o| USER_SETTINGS : "拥有"
    USERS ||--o{ NOTIFICATIONS : "接收"
    CATEGORIES ||--o{ NEWS : "包含"
    USERS ||--o{ FAVORITES : "创建"
    NEWS ||--o{ FAVORITES : "被收藏"
    USERS ||--o{ BROWSING_HISTORY : "记录"
    NEWS ||--o{ BROWSING_HISTORY : "被浏览"
```

### 存储约定

- 数据库名 `ai_news_hub`，使用 InnoDB、`utf8mb4` 和 `utf8mb4_0900_ai_ci`。表名和字段名采用小写下划线命名。
- 数据库连接使用 UTC。DATETIME 按 UTC 写入，API 输出带时区的 ISO 8601 时间，前端按本地时区展示和分组。BIGINT 标识符以字符串返回前端。
- 下表中“—”代表没有默认值，写入方必须提供。自增列由数据库生成。“自动更新”表示该行其他字段发生实际变化时由数据库更新时间。
- 每张表的 id 为主键，user_settings 例外，其主键为 user_id。布尔开关使用 TINYINT UNSIGNED 并通过 CHECK 限制为 0 或 1。下文的长度、格式及图片数组规则由应用校验。

## 2. 字段字典

### 2.1 users · 用户（12 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `id` | BIGINT UNSIGNED | 否 | 自增 | 主键 |
| `username` | VARCHAR(50) | 否 | — | 登录名，唯一。4～20 位英文字母、数字或下划线，统一小写 |
| `password_hash` | VARCHAR(255) | 否 | — | Argon2id 编码结果，使用 pwdlib，禁止返回前端 |
| `nickname` | VARCHAR(50) | 否 | — | 允许重名，注册时未填写则取用户名 |
| `avatar` | VARCHAR(255) | 是 | NULL | 头像相对路径，空时前端显示默认头像 |
| `email` | VARCHAR(255) | 是 | NULL | 预留邮箱，唯一，未填写时使用 NULL |
| `phone` | VARCHAR(20) | 是 | NULL | 预留手机号，唯一，保留区号和前导零 |
| `status` | TINYINT UNSIGNED | 否 | 1 | 账号状态，0 禁用，1 正常 |
| `auth_version` | INT UNSIGNED | 否 | 1 | 认证版本，改密时原子递增。登录会话和 JWT 均保存签发时版本 |
| `last_login_at` | DATETIME | 是 | NULL | 最近一次成功登录时间 |
| `created_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录创建时间 |
| `updated_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录更新时间，自动更新 |

### 2.2 categories · 新闻分类（6 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `id` | INT UNSIGNED | 否 | 自增 | 主键 |
| `name` | VARCHAR(50) | 否 | — | 分类名称，唯一 |
| `sort_order` | INT UNSIGNED | 否 | 0 | 越小越靠前，同值按 id 升序 |
| `is_enabled` | TINYINT UNSIGNED | 否 | 1 | 0 禁用，1 启用 |
| `created_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录创建时间 |
| `updated_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录更新时间，自动更新 |

### 2.3 news · 新闻（12 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `id` | BIGINT UNSIGNED | 否 | 自增 | 主键 |
| `category_id` | INT UNSIGNED | 否 | — | 所属分类，每篇新闻只属于一个分类 |
| `title` | VARCHAR(255) | 否 | — | 标题，建议 1～100 字符，允许重复 |
| `summary` | VARCHAR(500) | 是 | NULL | 独立摘要，建议 80～200 字符 |
| `content` | MEDIUMTEXT | 否 | — | Markdown 正文，正文图片内嵌，渲染时禁用未经处理的 HTML |
| `cover_images` | JSON | 否 | — | 图片路径数组，长度为 0、1 或 3。无图显式写入空数组 |
| `source` | VARCHAR(100) | 否 | — | 新闻来源 |
| `view_count` | INT UNSIGNED | 否 | 0 | 累计浏览量，含游客 |
| `status` | TINYINT UNSIGNED | 否 | 1 | 发布状态，0 下架，1 已发布 |
| `published_at` | DATETIME | 否 | — | 新闻实际发布时间，用于信息流排序 |
| `created_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录创建时间 |
| `updated_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录更新时间，自动更新 |

### 2.4 user_settings · 用户设置（5 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `user_id` | BIGINT UNSIGNED | 否 | — | 共享主键，关联用户 |
| `notification_enabled` | TINYINT UNSIGNED | 否 | 1 | 是否生成新的普通站内消息 |
| `history_enabled` | TINYINT UNSIGNED | 否 | 1 | 是否记录新的个人浏览行为 |
| `created_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录创建时间 |
| `updated_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录更新时间，自动更新 |

### 2.5 notifications · 站内消息（7 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `id` | BIGINT UNSIGNED | 否 | 自增 | 主键 |
| `user_id` | BIGINT UNSIGNED | 否 | — | 所属用户 |
| `type` | TINYINT UNSIGNED | 否 | — | CHECK 限定 1 系统、2 安全、3 互动 |
| `title` | VARCHAR(100) | 否 | — | 消息标题 |
| `content` | TEXT | 否 | — | 纯文本正文，建议最多 2000 字符 |
| `read_at` | DATETIME | 是 | NULL | 首次阅读时间，NULL 表示未读 |
| `created_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 记录创建时间 |

### 2.6 favorites · 收藏（4 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `id` | BIGINT UNSIGNED | 否 | 自增 | 主键 |
| `user_id` | BIGINT UNSIGNED | 否 | — | 所属用户 |
| `news_id` | BIGINT UNSIGNED | 否 | — | 关联新闻 |
| `created_at` | DATETIME | 否 | CURRENT_TIMESTAMP | 收藏时间 |

### 2.7 browsing_history · 浏览历史（6 字段）

| 字段 | 类型 | 可空 | 默认值 | 说明 |
|---|---|:---:|---|---|
| `id` | BIGINT UNSIGNED | 否 | 自增 | 主键 |
| `user_id` | BIGINT UNSIGNED | 否 | — | 所属用户 |
| `news_id` | BIGINT UNSIGNED | 否 | — | 关联新闻 |
| `view_count` | INT UNSIGNED | 否 | 1 | 个人浏览次数，CHECK 限定至少为 1 |
| `last_viewed_at` | DATETIME(6) | 否 | CURRENT_TIMESTAMP(6) | 最后浏览时间，重复浏览时主动更新 |
| `created_at` | DATETIME(6) | 否 | CURRENT_TIMESTAMP(6) | 本条记录的首次浏览时间 |

## 3. 外键与生命周期

外键统一使用 ON UPDATE RESTRICT。以下删除策略仅在物理删除父记录时生效。

| 子表字段 | 引用字段 | ON DELETE |
|---|---|---|
| news.category_id | categories.id | RESTRICT |
| user_settings.user_id | users.id | CASCADE |
| notifications.user_id | users.id | CASCADE |
| favorites.user_id | users.id | CASCADE |
| favorites.news_id | news.id | CASCADE |
| browsing_history.user_id | users.id | CASCADE |
| browsing_history.news_id | news.id | CASCADE |

分类下仍有新闻时禁止物理删除分类。分类禁用、账号禁用和新闻下架都只修改状态，不触发级联删除。用户设置的共享主键保证每位用户最多一份设置，注册事务负责保证初始记录存在。

## 4. 索引清单

除 7 个主键外，以下索引按列顺序列出，未标注方向时为升序。联合唯一约束与对应唯一索引只创建一次。外键复用以相应列开头的现有索引。

| 表 | 索引名 | 类型 | 列顺序 | 用途 |
|---|---|---|---|---|
| users | uk_users_username | 唯一 | username | 登录、注册去重 |
| users | uk_users_email | 唯一 | email | 邮箱唯一性 |
| users | uk_users_phone | 唯一 | phone | 手机号唯一性 |
| categories | uk_categories_name | 唯一 | name | 分类去重 |
| news | idx_news_category_status_publish | 普通 | category_id, status, published_at DESC, id DESC | 分类列表、相关推荐 |
| news | idx_news_status_publish | 普通 | status, published_at DESC, id DESC | 推荐首屏及分页 |
| notifications | idx_notifications_user_created | 普通 | user_id, created_at DESC, id DESC | 消息列表 |
| notifications | idx_notifications_user_read | 普通 | user_id, read_at | 未读统计、全部已读 |
| favorites | uk_favorites_user_news | 唯一 | user_id, news_id | 防止重复收藏、查询收藏状态 |
| favorites | idx_favorites_user_created | 普通 | user_id, created_at DESC, id DESC | 我的收藏 |
| favorites | idx_favorites_news_id | 普通 | news_id | 新闻外键、按新闻统计 |
| browsing_history | uk_history_user_news | 唯一 | user_id, news_id | 历史去重及更新 |
| browsing_history | idx_history_user_viewed | 普通 | user_id, last_viewed_at DESC, id DESC | 历史列表 |
| browsing_history | idx_history_news_id | 普通 | news_id | 新闻外键、按新闻反查 |

**可选第 22 个索引**为 news 表的 `idx_news_status_views`，列顺序为 `status, view_count DESC, id DESC`。热门 Top 20 上线时再评估创建。浏览量每次变化都需要维护该索引。

## 5. 业务规则与事务边界

### 5.1 用户、设置和通知

- 修改密码时用用户 ID 和验证原密码时的 auth_version 作为更新条件。密码哈希更新、版本递增和安全通知在同一事务内提交。影响零行时重新认证。提交后只清理旧版本会话，认证和刷新均核对 MySQL 当前版本。
- 设置只更新显式提交的开关。记录个人历史或普通消息前，在同一事务中对当前用户设置行做共享锁定读取，持有至提交。与设置更新互斥。缺行时跳过受开关控制的写入并记录异常。安全消息不受开关限制。
- 互动消息类型 3 保留。V1 不生成首次收藏消息，删除再收藏也不触发通知。

- 注册时由 Service 层统一提交用户、默认设置和欢迎消息。先获取数据库生成的用户 ID，再写入关联行。任一步失败则整体回滚。
- 用户名注册与登录采用相同的大小写规范。邮箱和手机号未绑定时存 NULL，允许多名用户暂未绑定。禁用账号不能登录或访问受保护接口。
- 消息按接收人独立存储。关闭通知后停止生成新的系统与互动消息，安全消息照常生成。已有消息保留。
- 仅对当前用户 read_at 为空的消息写入首次阅读时间，全部已读遵循相同条件。未读角标统计 read_at 为空的记录。删除消息采用物理删除。
- 所有个人数据以服务端认证身份限定范围。游客可以浏览公开新闻，执行收藏等受保护操作时提示登录。

### 5.2 新闻可见性

推荐和热点是固定信息流，不写入分类表。推荐按发布时间倒序，热点按浏览量倒序，均以新闻 id 倒序打破平局。相关推荐限定同分类、排除当前新闻。列表不读取 content。

| 新闻状态 | 公开列表、搜索及相关推荐 | 直接访问详情 | 已有收藏及历史 |
|---|---|---|---|
| 已发布且分类启用 | 展示 | 允许 | 正常展示 |
| 已发布但分类禁用 | 隐藏 | 允许 | 正常展示 |
| 新闻已下架 | 隐藏 | 禁止 | 展示失效状态，可移除 |

公共缓存只保存公共新闻内容，收藏状态按用户单独查询。分类禁用或新闻下架时需要失效相关缓存。浏览量更新也可能改变 news.updated_at，该时间不能用于判断正文是否变化。

### 5.3 收藏与浏览

- 收藏已发布新闻时依靠联合唯一约束防重。重复收藏保留首次收藏时间，只把预期的重复键冲突视为已收藏。取消收藏物理删除，重复取消仍返回未收藏。再次收藏生成新记录。
- 获取详情不写浏览量。页面成功展示后单独上报一次浏览，服务端重新校验新闻可访问性。自动重新获取详情不触发上报。第一版不自动重试，上报失败不影响阅读。
- 每次有效上报原子递增 news.view_count。仅登录且开启历史记录时，同一事务按用户和新闻进行 UPSERT。首次写入次数 1，重复浏览原子加一，更新最后浏览时间并保留首次时间。并发上报应避免较早时间覆盖较晚时间。
- 关闭历史记录后保留已有历史，停止新增和更新。单条删除、全部清空仅物理删除当前用户的历史，新闻总浏览量保持不变。再次浏览从 1 开始。个人历史无法还原所有访问事件。
- 收藏及历史列表通过 news_id 关联新闻，保留下架项。消息、收藏用 created_at 和本表 id 倒序分页，历史用 last_viewed_at 和本表 id 倒序分页。游标携带两个排序值。历史顺序可能变化，从详情返回时刷新首屏。

## 6. 建模验收清单

以下是后续实现时的验证场景，尚未运行数据库测试。

| 场景 | 预期结果 |
|---|---|
| 注册过程中设置写入失败 | 用户、设置和欢迎消息均未提交 |
| 两名用户均未绑定邮箱和手机号 | 可注册，重复绑定同一非空值被拒绝 |
| 并发收藏同一篇新闻 | 同一用户只保留一条收藏，时间不被重写 |
| 同一用户首次并发上报两次浏览，均成功且历史开启 | 总浏览量增加 2，个人历史一行、次数为 2 |
| 游客访问或用户关闭历史后上报 | 总浏览量增加，个人历史不变 |
| 重复标记已读、全部已读 | 保留原首次阅读时间，不修改他人消息 |
| 新闻下架后访问旧链接 | 详情不可读，收藏和历史可移除 |
| 多行共享同一排序时间 | 静态数据集分页按 id 打破平局，无重复或遗漏 |
