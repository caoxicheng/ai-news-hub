# 首版后端与 H5 联调验收

## 结论与范围

首版 29 个业务接口已注册。验收包含代码审查、路径与认证声明比对、MySQL 和 Redis 隔离集成测试、开发环境只读检查、前端生产构建和浏览器联调。本次未发布到公网。AI 问答、管理后台及真实新闻采集不在本轮范围。

## 审查结果

| 范围 | 检查结果 |
|---|---|
| 认证与权限 | 核对 Bearer、刷新 Cookie、可信来源、访问令牌版本、改密后的会话撤销。个人资源使用当前登录身份。发现详情和浏览上报的 OpenAPI 原声明缺少游客模式，已修正并增加契约测试 |
| 数据库 | 本地 Alembic 当前版本为 0001，与 head 一致。alembic check 未发现模型漂移。检查收藏唯一键、历史计数、消息首次阅读、设置局部更新及事务边界 |
| 新闻与缓存 | 检查公开查询与个人状态分离、分类及上下架规则。列表热度允许缓存滞后，详情核对当前发布状态与阅读量。手工改分类时仍要按架构文档失效相关缓存 |
| 文件与配置 | 核对头像格式、大小、重编码及静态映射。Git 仅跟踪示例环境文件。后端容器以 UID 10001 运行，上传目录可写 |
| 部署 | 原生产后端就绪探针仅查 MySQL，已加入 Redis PING。以替代域名及占位凭据检查 Compose，只有 web 发布端口。隔离 Nginx 容器使用临时证书验证语法，首页、新闻深链接、设置和新闻图片返回 200，/docs、/openapi.json、/health/db 及不存在的静态脚本返回 404 |
| H5 | 390 像素手机视口与桌面视口验证首页。修复频道切换导致纵向位置跳动的问题。验证搜索、连续分页、热点、详情、相关推荐、注册登录、继续收藏、个人列表、消息已读和删除、设置、昵称、头像、改密、刷新恢复和退出。Chrome 在 localhost 开启 Secure Cookie 时刷新后保持登录，另一标签页退出后个人资料同步隐藏 |

## 复验方式

在 backend 目录执行。集成测试使用 Docker 临时实例，迁移和数据写入在隔离测试库内完成。普通 pytest 自动发现不包含 mysql_ 和 redis_ 开头的集成文件，需显式指定。

```sh
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked alembic current
uv run --locked alembic check
uv run --locked python -m pytest -q tests/test_*.py tests/mysql_*.py tests/redis_sessions.py
```

本轮 233 项通过。[接口契约测试](../backend/tests/test_contract.py)检查文档和 OpenAPI 的请求方法、路径与认证模式。各业务行为由独立的单元测试及集成测试验证。前端见 [H5 开发和构建](../frontend/README.md)。

## 正式上线前

- 使用实际域名、证书和独立生产密钥按[部署说明](deployment.md)复验 HTTPS、Cookie、反向代理、头像持久化及备份恢复。生产镜像不导入模拟数据，新库需另行准备内容。
- 浏览器联调使用临时账号、隔离数据库与本地 Chrome。真机 Safari、弱网、多标签并发刷新、长时间运行和生产容量仍需在目标环境验证。
- 前端使用同源代理。站点改成跨域直连时，需要同时调整客户端 API 地址、可信来源和 Cookie 策略。
