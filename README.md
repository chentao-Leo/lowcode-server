# lowcode-server

独立的低代码大屏后端，与 `lowcode`、`csm3`、`vrpweb3` 平级。可被不同项目接入，不导入任何宿主代码，也没有登录页或独立账号体系。

运行版本：Python 3.12、Django 5.2 LTS、Django REST Framework 3.16。开发使用 SQLite，部署可配置独立 PostgreSQL 数据库。`requirements.lock` 记录本次实际验证版本，`requirements.txt` 记录版本范围。

## 已实现

- 接入项目管理命令，项目密钥只存密码哈希；宿主后端换取短期 Bearer 令牌。
- 项目隔离、外部用户身份、大屏所有者与成员角色、令牌范围校验。
- 大屏分页、搜索、排序、新建、读取、改名、整树保存、软删除。
- 基于修订号的并发保存保护；冲突返回真实 HTTP 409。
- 不可变历史快照、恢复为新草稿。
- 发布指定快照并记录渲染器资源版本、授权读取、可选公开读取、幂等下线。
- `lcd-project / 1.0.0` JSON 导入导出，与当前低代码前端本地存档兼容。
- 结构、大小、深度、节点 ID、业务组件、数据源配置校验；剔除临时 `previewProps`。
- 操作审计记录、请求追踪号、跨域来源白名单和 OpenAPI 文档。

## 先选启动方式

| 场景 | 启动方式 | 数据与身份 |
| --- | --- | --- |
| 现在和 `lowcode` 前端联调 | `start-mock.ps1`，监听 8000 | 专用 `.data/mock.sqlite3`，演示身份 `mock-developer` |
| 为其他项目配置接入 | 常规 `migrate`、创建接入项目、`runserver`，本地示例监听 8000 | `.env` 指定的独立数据库，由宿主认证用户 |
| 正式部署 | WSGI 服务加载 `config.wsgi:application` | 正式独立数据库、HTTPS、宿主短期令牌；关闭 Mock |

两种本地启动方式不能同时占用 8000。当前前端开发代理目标固定为 `http://127.0.0.1:8000`。

## 方式一：当前前端 Mock 联调

本机已有 `.venv` 和依赖，直接在 PowerShell 运行：

```powershell
cd E:\789\lowcode-server
.\start-mock.ps1
```

脚本会在当前进程选择 SQLite 和本目录 `.data/mock.sqlite3`，执行首次迁移、确保存在 `local-mock` 接入项目，并开启本机开发会话。不会使用 `.env` 中的 PostgreSQL 连接，也不会改写 `.env` 文件。停止后恢复脚本改动过的进程环境变量。

另外打开一个 PowerShell 窗口：

```powershell
cd E:\789\lowcode
npm run dev
```

访问 [设计器](http://127.0.0.1:5173/)，选择「载入示例」，保存后从「存档」重新打开。完整按钮与文件对应见 [前后端联调说明](../lowcode/docs/前后端联调.md)。

停止后端或前端：在各自窗口按 `Ctrl+C`。重启仍读取原来的 Mock 数据库，不会清空大屏。`mock.sqlite3` 与常规 `lowcode.sqlite3` 不共享数据；不要通过删除数据库解决连接错误。

如果本机策略禁止运行 `.ps1`，可在专用 PowerShell 窗口使用等价命令，无须修改全局执行策略：

```powershell
cd E:\789\lowcode-server
$env:LOWCODE_DEBUG = '1'
$env:LOWCODE_DB_ENGINE = 'sqlite'
$env:LOWCODE_DB_NAME = 'E:\789\lowcode-server\.data\mock.sqlite3'
$env:LOWCODE_DEV_MOCK = '1'
.\.venv\Scripts\python.exe manage.py runmockserver
```

这些手动环境变量会留在当前窗口；切换常规启动时使用新窗口。`runmockserver` 校验数据库必须是本项目的 `.data/mock.sqlite3`，并只监听 `127.0.0.1:8000`。

## 新电脑首次准备 Python 环境

首次拿到源码时先使用 Python 3.12 创建虚拟环境；本工作区已经建好 `.venv` 并安装依赖，无需重复执行创建环境和安装命令。

```powershell
cd E:\789\lowcode-server
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe manage.py check
```

如果 Python 3.12 不在 `py` 启动器中，请用其实际解释器路径替换第一条创建环境命令。当前机器已通过内置 Python 3.12 创建环境，之后所有操作都使用 `.venv\Scripts\python.exe`。

环境必须是 Python 3.12，虚拟环境目录统一叫 `.venv`，不用 `.venv312`。以上命令不要求先激活虚拟环境。依赖准备完成后选择上面的 Mock 启动，或下面的常规启动。

## 方式二：常规启动并对接宿主

在新 PowerShell 窗口执行。首次部署先检查 `.env` 的数据库配置，只能指向此低代码服务自己的数据库，再运行迁移。

```powershell
cd E:\789\lowcode-server
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# 先编辑并核对 .env，再执行下面命令；迁移会写入该配置对应的数据库。
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py create_integration project-a --name "项目 A"
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

`.env.example` 默认选择 SQLite；未指定 `LOWCODE_DB_NAME` 时使用 `.data/lowcode.sqlite3`。本次 Mock 联调没有初始化该常规数据库。`create_integration` 只在首次创建时运行，日常重启仅运行 `runserver`。命令会显示 Client ID 和仅本次可见的 Client Secret，请保存到宿主后端的密钥配置中，不要交给浏览器。

常规启动不会自动提供前端用户身份。要在浏览器访问存档，必须按 [其他项目接入手册](docs/接入其他项目.md) 实现宿主会话接口或注入令牌提供器。所有 API 路径均不带末尾 `/`。

- 连接检查：[GET /health](http://127.0.0.1:8000/health)，返回 `status:true`、`database:"ok"`
- OpenAPI：[GET /api/v1/openapi.json](http://127.0.0.1:8000/api/v1/openapi.json)
- 接口说明：[docs/api.md](docs/api.md)
- 实际验证记录：[docs/validation.md](docs/validation.md)

## 宿主如何接入

1. 在低代码服务中创建一个接入项目，将它的密钥配置到宿主后端。
2. 用户在宿主系统完成登录，宿主后端校验自己的登录态和业务权限。
3. 宿主后端以 Basic 项目凭证请求 `/api/v1/auth/token`，传入真实外部用户标识和允许的操作范围。
4. 浏览器只接收短期令牌，调用低代码 API；默认有效期 900 秒，到期由宿主后端重新换取。
5. 另一个宿主使用另一个接入项目，其用户、大屏、成员及发布数据彼此隔离。

令牌是 Django 签名的不透明字符串，不是 JWT。客户端只负责携带，不能自行构造、修改用户或扩大权限。服务端每次请求检查项目启用状态与凭证代数，轮换密钥会撤销旧访问令牌。

前端已经完成存档、版本、发布与运行页对接。宿主需要补充的是自己的身份桥接与业务数据接口，具体代码、路由、文件位置见 [其他项目接入手册](docs/接入其他项目.md)。iframe 内部的设计器与画布必须同源；跨源宿主通信尚未内置，需要宿主自行实现并校验消息来源。令牌不放进 URL。

## 后端文件对应

以下路径相对 `E:\789\lowcode-server`。

| 文件 | 负责什么 | 什么时候需要查看或修改 |
| --- | --- | --- |
| `start-mock.ps1` | 设置隔离 Mock 环境并启动 | 本机联调启动 |
| `manage.py` | Django 命令入口 | 迁移、项目管理、常规本地启动 |
| `.env.example` / `.env` | 配置样例 / 本机实际配置 | 数据库、域名、CORS、签名密钥；`.env` 不提交 |
| `requirements.lock` | 已验证依赖版本 | 新环境安装 |
| `config/settings.py` | 读取本服务配置、数据库、DRF | 部署配置规则 |
| `config/urls.py` | HTTP 路径对应视图 | 查接口入口、增加接口 |
| `config/wsgi.py` | WSGI application | 正式部署入口 |
| `platform_api/models.py` | 接入项目、大屏、成员、版本、发布、审计表 | 数据结构及约束 |
| `platform_api/views.py` | 存档、快照、发布等请求处理 | 接口行为 |
| `platform_api/serializers.py` | 输入字段和类型 | 查请求参数、增加字段 |
| `platform_api/authentication.py` | Basic 换令牌、Bearer 校验 | 宿主认证接入 |
| `platform_api/permissions.py` | 项目隔离与对象角色判断 | 查范围和成员权限 |
| `platform_api/services.py` | 事务、修订号检查、快照、审计 | 查保存冲突和写入逻辑 |
| `platform_api/schema.py` / `parsers.py` | 页面协议和 JSON 请求边界 | 导入失败、结构或大小错误 |
| `platform_api/presentation.py` | API 返回字段与文件存档格式 | 前后端 DTO 对照 |
| `platform_api/responses.py` / `middleware.py` | 错误、追踪号、CORS | 排查状态码和跨域问题 |
| `platform_api/dev.py` | 显式开启的本机 Mock 会话 | 只用于开发身份 |
| `platform_api/management/commands/` | 创建项目、轮换密钥、启停项目、Mock 启动 | 管理命令实现 |
| `platform_api/migrations/0001_initial.py` | 首版独立表迁移 | 新数据库初始化 |
| `platform_api/openapi.py` / `docs/openapi.json` | 在线规范源 / 静态规范副本 | 接口契约；修改规范后同步副本 |
| `.data/mock.sqlite3` | 当前 Mock 大屏与版本数据 | 联调数据位置 |
| `.data/lowcode.sqlite3` | 常规 SQLite 默认库 | 普通启动且未指定其他数据库时 |
| `.data/dev-secret.key` | 本地签名密钥 | 保留以维持重启后的签名配置，不上传 |

## 管理接入项目

```powershell
# 创建：默认关闭项目管理员能力及公开发布能力
.\.venv\Scripts\python.exe manage.py create_integration project-a --name "项目 A"

# 宿主确实需要项目管理员范围时，在创建时显式开启
.\.venv\Scripts\python.exe manage.py create_integration project-admin --allow-admin

# 轮换：保留原项目开关，撤销旧密钥及全部旧令牌
.\.venv\Scripts\python.exe manage.py create_integration project-a --rotate

# 停用或重新启用：两者均撤销已有访问令牌
.\.venv\Scripts\python.exe manage.py set_integration_status project-a disable
.\.venv\Scripts\python.exe manage.py set_integration_status project-a enable
```

项目密钥代表宿主后端的信任边界：持有人可以为该接入项目声明外部用户和已允许的范围。宿主必须根据自己的真实登录用户决定 `externalUserId`，不能直接转发浏览器声称的用户或范围。不要让匿名浏览器访问宿主的换令牌接口。

## 配置与部署

本工程自动加载根目录 `.env`，进程环境变量优先。不会读取其他项目的 `.env`。

| 配置 | 用途 |
| --- | --- |
| `LOWCODE_DEBUG` | 本地为 1，部署设为 0 |
| `LOWCODE_SECRET_KEY` | 部署时必须显式设置，至少 32 个字符；多个服务实例必须一致 |
| `LOWCODE_ALLOWED_HOSTS` | 用逗号分隔服务域名 |
| `LOWCODE_CORS_ORIGINS` | 明确允许的前端来源，不支持 `*`；同源可留空 |
| `LOWCODE_DB_ENGINE` | `sqlite` 或 `postgresql` |
| `LOWCODE_DB_NAME` | SQLite 文件路径或独立 PostgreSQL 库名 |
| `LOWCODE_DB_HOST/PORT/USER/PASSWORD/SSLMODE` | PostgreSQL 连接参数 |
| `LOWCODE_TOKEN_TTL` | 令牌有效期，60 到 3600 秒，默认 900 |
| `LOWCODE_MAX_SCHEMA_BYTES` | JSON 请求及页面树大小限制，默认 2 MiB |
| `LOWCODE_MAX_NODES` | 主页面和业务组件定义的节点总数，默认 20000 |
| `LOWCODE_MAX_NODE_DEPTH` | 每份节点树的最大深度，默认 64 |
| `LOWCODE_MAX_JSON_DEPTH` | 包括 props 等任意 JSON 数据的最大深度，默认 128 |
| `LOWCODE_ALLOW_PUBLIC_RELEASES` | 服务层公开发布开关，默认 0 |
| `LOWCODE_DEV_MOCK` | 仅本机联调时为 1，常规及正式部署不启用；脚本自动设置 |

本地未配置密钥时会在 `.data/dev-secret.key` 生成随机开发密钥，使重启后令牌签名配置保持一致。该目录已被 Git 忽略。部署模式缺少密钥时直接拒绝启动，不使用默认生产密钥。

PostgreSQL 示例，数据库应提前为此服务单独建立：

```dotenv
LOWCODE_DEBUG=0
LOWCODE_SECRET_KEY=替换成足够长的随机密钥
LOWCODE_ALLOWED_HOSTS=lowcode-api.example.com
LOWCODE_CORS_ORIGINS=https://designer.example.com
LOWCODE_DB_ENGINE=postgresql
LOWCODE_DB_NAME=lowcode
LOWCODE_DB_USER=lowcode
LOWCODE_DB_PASSWORD=通过部署环境注入
LOWCODE_DB_HOST=127.0.0.1
LOWCODE_DB_PORT=5432
LOWCODE_DB_SSLMODE=require
```

使用平台的 WSGI 服务加载 `config.wsgi:application`，在 HTTPS 反向代理后运行。`runserver` 仅用于本地开发。部署时对换令牌接口设置入口限流；应用内置的 30 次/分钟限流按接入项目、单进程计数，不能替代网关对认证失败请求的限流。

迁移只针对新建低代码数据库执行，不能指向已有 CSM 业务库。迁移文件在 `platform_api/migrations/0001_initial.py`，包含本服务独立表。大屏删除为软删除，历史快照和审计保留；备份和清理策略由部署方管理。

## 发布与前端资源的关系

发布接口冻结的是页面 JSON，并记录 `rendererVersion`。运行时接口返回发布快照供前端渲染，不在 Python 中渲染 Vue，也不会生成或托管前端资源。

部署方需要保留对应构建的物料、渲染器及图片资源，不能只保留 JSON。页面表达式与函数在前端执行，编辑者需要可信；公开运行页应部署在独立来源，避免页面脚本接触管理后台凭据。

公开访问默认关闭。必须同时在服务环境中开启 `LOWCODE_ALLOW_PUBLIC_RELEASES=1`、在创建接入项目时使用 `--allow-public`，并在发布请求中显式提交 `access=public`。关闭任一开关、停用项目、下线发布或删除大屏后，旧运行时请求都会失效，包括携带旧 ETag 的请求。

## 首版范围

本版交付独立后端的存档、权限、版本和发布闭环。图片上传与对象存储、数据源凭据管理与代理、轮询编排、多人实时协作、渲染器资源托管未实现。现有 Page.dataSources 配置会随存档原样保存，服务端不会请求其中的 URL 或执行表达式。

## 本地检查

前端 Mock 联调可在本目录运行 `.\start-mock.ps1`，然后在 `E:\789\lowcode` 运行 `npm run dev`。
该启动方式使用专用 `.data/mock.sqlite3` 和固定演示用户，允许本机获取短期开发令牌，不需要登录页。
`LOWCODE_DEV_MOCK` 必须显式开启且 `DEBUG=True`、请求来源为环回地址时，`POST /api/v1/dev/session` 才生效；正式环境不可开放该路由的开发能力。
完整操作与宿主认证对接方式见 [前后端联调说明](../lowcode/docs/前后端联调.md)。

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pip check
```

按工作区规范，本次新增的验收脚本在测试和必要回归后清理，命令、覆盖范围和实际结果保留在 `docs/validation.md`。不能直接复跑已清理的临时用例；正式接入前应建立接入方自己的持续测试。

## 启动问题排查

| 现象 | 原因与处理 |
| --- | --- |
| 找不到 `.venv\Scripts\python.exe` | 按“新电脑首次准备”创建 Python 3.12 环境；不要使用旧 Python 3.8 venv |
| `No module named django` | 确认使用本服务 `.venv` 的 Python，再按 lock 安装依赖 |
| 8000 已占用 | 已有服务或另一个后端窗口在运行；先确认旧进程归属，在原窗口 Ctrl+C 停止；不盲目结束其他项目进程 |
| `no such table` | 当前数据库尚未迁移，或选错数据库；核对配置后只迁移本服务独立数据库 |
| Mock 会话 404 | 普通 runserver 没有开启开发会话；当前联调使用 `start-mock.ps1` |
| 常规启动会话路由 404 | 宿主桥接 `/api/lowcode/session` 尚未实现或代理错误，参照接入手册 |
| `DisallowedHost` | 将实际访问服务域名加入 `LOWCODE_ALLOWED_HOSTS`，不要写 URL 协议或路径 |
| 健康接口成功但存档列表为空 | 健康检查只执行连接查询；还要检查迁移、所选数据库、接入项目、用户及成员权限 |
| 改 `.env` 后没生效 | 重启服务，并检查当前窗口是否有优先级更高的进程环境变量 |
| 签名密钥配置错误 | 正式模式需显式设置至少 32 字符的 `LOWCODE_SECRET_KEY`；多个实例保持一致 |

端口和代理的详细对应见 [前端联调说明](../lowcode/docs/前后端联调.md)。不要把常规数据库切换和 Mock 数据“消失”混为一谈，两份数据库本来独立。
