# 本次交付验证记录

日期：2026-10-26。范围：全新 `E:\789\lowcode-server`，未接入 CSM 或其他宿主项目。

## 环境

- Python 3.12.14，虚拟环境统一为 `.venv`。
- Django 5.2.18，Django REST Framework 3.16.1，psycopg/psycopg-binary 3.3.6。
- 完整依赖版本保存在 `requirements.lock`。
- 使用 Django 隔离 SQLite 测试库及单独临时 SQLite 文件，不连接已有业务数据库。

## 实际执行

| 命令 | 结果 |
| --- | --- |
| `.venv\Scripts\python.exe manage.py check` | 通过，无系统检查问题 |
| `.venv\Scripts\python.exe manage.py makemigrations --check --dry-run` | 通过，无遗漏迁移 |
| `.venv\Scripts\python.exe -m pip check` | 通过，无依赖冲突 |
| `.venv\Scripts\python.exe manage.py test _verification --noinput --verbosity 1` | 最终回归 37 项全部通过 |
| `.venv\Scripts\python.exe _verification\http_smoke.py` | 17 个真实本机 HTTP 请求全部通过 |

最初 33 项验收通过后，增加了数据源参数类型、业务组件参数唯一性、项目管理员和成员撤权后的 ETag 权限检查，最终 37 项回归通过。期间未发现未解决的失败用例。

## 覆盖范围

- 项目 Basic 凭证换令牌、正确及错误凭证、过期/篡改/异常声明令牌。
- 项目停用和凭证轮换立即撤销令牌；管理员能力必须显式启用。
- 同名外部用户跨项目隔离、非成员不可见、项目管理员不能跨项目。
- 所有者、viewer、editor、publisher 的读取/编辑/成员管理/发布边界。
- JSON 请求大小、嵌套深度、节点数量、重复键、NaN、非有限数、非法维度等输入边界。
- 主树 ID 唯一性、业务组件独立 ID 作用域、参数唯一性、临时上下文剔除。
- 保存、改名和删除的修订号检查；冲突不产生部分写入。
- 真实双线程同时提交同一修订号，最终一个 HTTP 200、另一个 HTTP 409，修订号只增加一次。
- SQLite 临时锁忙返回 503，测试只对此类暂时错误重试；不会用旧修订号覆盖新内容。
- 历史快照不可通过 API 修改，恢复仅产生新草稿，已发布快照不受草稿编辑影响。
- 发布默认私有，公开需要服务和项目双开关；私有运行时需要对象权限。
- ETag 304 不绕过认证、成员撤权、下线或删除检查。
- 发布下线幂等，大屏软删除后其发布均不可读。
- 存档导入总是新建，导出为 `kind/version/name/savedAt/tree` 原生格式。
- 列表分页、搜索、排序、OpenAPI 引用完整性、未知路由、CORS 来源白名单、请求追踪与审计。
- 管理命令的项目创建、密钥轮换和停用。

真实 HTTP 验证使用临时端口启动 WSGI 服务，走真实网络请求和默认 PBKDF2 项目密钥校验，完成换令牌、新建、保存、冲突、快照、发布、私有读取、草稿与发布隔离、导出、导入、下线、删除。测试结束后服务关闭、临时数据库清理。

## 测试文件清理

创建前基线：新工程不存在测试目录或已有用例。本任务新增的临时验收文件只有：

- `_verification/__init__.py`
- `_verification/test_api.py`
- `_verification/http_smoke.py`

前端联调阶段另增加 `_verification/test_dev.py`，验证 Mock 会话仅显式开启、本机地址和 DEBUG 模式可用。结果记录后已按清单逐个删除上述 4 个临时 Python 文件与 3 个缓存文件，并移除空目录 `_verification`；前端临时客户端脚本及其缓存也已删除。正式业务代码、迁移、文档、依赖清单和虚拟环境保留。41 项临时用例已清理，不能声称可以直接复跑。

## 未验证与范围限制

- PostgreSQL 配置和驱动已提供，尚未连接真实 PostgreSQL 实例运行迁移或并发验收。不能将 SQLite 通过结果视为 PostgreSQL 生产验证。
- 未验证生产 WSGI/HTTPS 代理、多实例限流、备份恢复或实际部署。
- 已对接现有 Vue 前端并使用本机 Mock 身份和业务数据；尚未接入任何正式宿主身份或真实业务数据。
- 文件上传、外部数据源代理和渲染器资源托管不在本次首版范围。

## 2026-10-26 前端联调补充

- `manage.py test _verification --noinput --verbosity 1`：41 项通过（原 37 项 + Mock 会话 4 项）。
- `_verification/http_smoke.py`：17 次真实 HTTP 请求通过，隔离数据库与服务已关闭。
- 前端 `npm run build`：TypeScript 检查及生产构建通过；存在打包体积超过 500 kB 的警告，未做无关拆包。
- 前端 `npm run check:project-store`：24 项通过；`npm run check:datasource`：22 项通过。
- 前端 `npm run check:simulator`：22 项通过；最后一次 `npm run typecheck` 通过。
- 临时前端客户端脚本 `scripts/check-lowcode-temporary.ts`：并发获取令牌去重、409 错误提示、401 后刷新会话通过；再经真实 Vite 代理完成新建、保存、冲突、快照、发布、运行、导出、导入、改名、恢复、下线、删除。
- 实际浏览器：保存「Mock 联调运营大屏」至独立后端成功，创建 V1 并私有发布成功；新窗口读取发布快照，Mock KPI、工单、公告、饼图与柱图均已渲染；从存档列表重新打开成功。
- 演示存档及其首个发布保留在专用 `.data/mock.sqlite3`，临时 API 验证存档已软删除。未触及默认开发库和其他项目数据库。
- 新界面沿用当前 Vue 3 项目的按钮、弹层与样式；CSM 的 Vue 2 组件不适用于此独立项目，未引入额外 UI 依赖。
