# 内网 163 怎么更新低代码

低代码的开发和发布环境各有自己的文件目录。`38201` 和 `38202` 是对应的 CSM 访问端口，更新后从这些端口打开低代码验证。日常发前端只传 `dist`，发后端只传代码和依赖清单。打开 **Windows PowerShell**（提示符以 `PS` 开头），改了哪端就复制对应的一条命令。

## 更新开发环境 38201

前端：本地执行 `npm run build`，上传生成的 `dist`，服务器切换到新文件。

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side web
```

后端：上传 API 代码，重启开发 API。只有依赖清单变了，服务器才安装新的依赖；安装失败会保留原运行版本。

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side api
```

看到 `Published ... to dev` 后去 [38201 的 CSM 低代码](https://172.30.1.163:38201/lowcode/designer/) 验证。如果两端都改了，先发后端，再发前端。

## 开发验证后更新发布环境 38202

使用 **38201 当前正在运行的对应文件**。执行前确认开发端运行的是你刚验证的版本。

前端：

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side web -Environment release
```

后端：

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side api -Environment release
```

看到 `Published ... to release` 后去 [38202 的 CSM 低代码](https://172.30.1.163:38202/lowcode/designer/) 验证。

163 从 `/srv/lowcode-csm-internal/files/dev` 和 `/srv/lowcode-csm-internal/files/release` 读取文件。容器仍复用固定的 Nginx 和 Python 运行环境；日常更新不用自己构建镜像、编写 Compose、登录服务器或打客户包。命令使用已配置的 163 SSH 登录。

## 本机联调（改源码时才需要）

只想检查低代码能否使用：按原流程启动本地 CSM，从菜单打开低代码。CSM 会按当前开发库或测试库选择 163 上对应的低代码服务，需要连接内网；本地 CSM 修改仍沿用原来的 CSM 数据库连接。

- 修改低代码前端：在低代码前端仓库运行 `npm run dev:csm`，并在启动 CSM 前端前设置 `$env:LOWCODE_DEV_FRONTEND_URL = 'http://127.0.0.1:5173'`。页面使用本机源码，低代码 API 仍转发到当前 CSM 环境的 163 低代码服务，读写服务器对应的 SQLite。
- 修改 CSM 前端或后端：仍按 CSM 原来的启动方式运行。CSM 后端继续使用原来配置的 CSM 数据库和登录会话；不要把低代码 API 地址改成 `127.0.0.1:8000`。
- 本机联调不要启动 `lowcode-server`，也不要设置 `LOWCODE_CONFIG_FILE`、`LOWCODE_DB_NAME` 或 `LOWCODE_SECRET_KEY`，不要创建本机 SQLite。服务器上的低代码 API 和 SQLite 才是联调数据源。

```powershell
cd E:\789\lowcode\lowcode
npm run dev:csm

# 在 CSM 前端仓库的 PowerShell 中执行
cd E:\789\csm\csm3
$env:LOWCODE_DEV_FRONTEND_URL = 'http://127.0.0.1:5173'
npm run serve
```

打开本地 CSM，登录后从菜单进入低代码。当前 CSM 主库为开发库（61001）时选择 163 开发低代码实例；为测试库（61002）时选择 163 测试低代码实例。设计器页面来自本机 5173，低代码 API 请求转发到所选服务器实例。开发 API 的请求与响应定义见 [OpenAPI](../../docs/openapi.json)。

上述端口切换只选择低代码环境，CSM 的 Redis 会话和登录注销逻辑保持原样。本地与服务器使用不同 Redis 时，CSM 开发代理会先让当前本地 CSM 校验登录，再携带最长 15 秒的会话证明；服务器 CSM 低代码探针使用原有签名配置验签，并重新验证用户和权限。证明绑定环境、Cookie、方法及请求路径，不改变宿主登录存储，也不新增密钥文件。登录验证通过后，低代码存档使用服务器对应 SQLite，CSM 业务数据请求仍由当前 CSM 后端按原方式处理。

此适配需配套更新本地 CSM 低代码模块、CSM 前端开发代理、服务器 CSM 低代码探针、服务器低代码 API 和低代码前端，再重启本地 CSM 前后端。若只更新页面而服务器仍运行旧探针或旧 API，会继续返回登录失效。服务器原有 Cookie 登录和其他客户接入流程保持原方式。

编辑器固定首次会话的项目标识，私有请求带 `X-Lowcode-Integration: <slug>:<id>`。环境切换后，API 返回 `409 INTEGRATION_CHANGED`，旧画布不能经重试自动写入新环境；切回原环境后可以保存原修改，重新打开页面才进入另一环境。切换前的迟到响应也会被丢弃。

### 本次会话适配的配套检查

2026 年 11 月 18 日只读核对的实际映射如下。服务器沿用 `release` 名称表示 CSM 的测试环境，不应为统一名字新建数据目录或项目。

| CSM 主库端口 | 低代码入口 | 服务器名称及接入标识 | SQLite |
| --- | --- | --- | --- |
| 61001 | 18083 | dev / csm-dev | `/srv/lowcode-dev/data/lowcode.sqlite3` |
| 61002 | 18082 | release / csm-release | `/srv/lowcode-release/data/lowcode.sqlite3` |

开发 CSM uWSGI 已声明 `CSM_LOWCODE_ENVIRONMENT=dev`；测试 CSM 的 `/cubesec/release/CSM/uwsgi/csm.ini` 需在 `[uwsgi]` 下声明 `env = CSM_LOWCODE_ENVIRONMENT=test`。测试 CSM 的低代码视图是编译后的 `.so`，应通过原构建流程更新；仅覆盖 `.py` 无效。两端都要更新低代码 `views`、`session_bridge`、`urls.py` 并重载 uWSGI。CSM 低代码 `urls.py` 排除两个精确探针的操作日志，不应记录会话证明。

低代码先在 dev 更新 API 与前端并验收，再按本页的 `-Environment release` 命令提升同一份已验证产物。默认发布命令只更新 dev，不会同时更新测试。保留现有 SQLite、接入标识和认证配置。上面是部署范围说明，不代表已部署或已获部署授权。

### 隔离回归记录

2026 年 11 月 18 日完成以下检查。临时用例均从 stdin 或内存执行，没有新增测试文件，未写入真实业务数据库，也没有部署或重载共享服务。

| 检查 | 结果与边界 |
| --- | --- |
| CSM 短时证明、权限和日志 | 真实 Django 3.0 隔离验证；证明绑定 Cookie/环境/方法/路径，退出不能续签；两个精确探针不写操作日志，普通业务日志保留 |
| API 登录至保存、重新读取 | 当前源码在已安装的 API 依赖环境内存加载；28 次 ASGI 请求通过，使用两套内存 SQLite 和模拟宿主身份接口，覆盖首页、草稿、版本冲突、对象归属、只读角色和 Cookie 续期 |
| 开发／测试隔离 | 旧页面的私有读写返回 409；不同环境不能复用 CSRF 或读取另一环境对象，拒绝请求没有产生记录 |
| 前端恢复及并发 | 新旧 API 下反复重试不误写；切回原环境可保存完整画布，迟到响应返回 STALE_RESPONSE 且不覆盖新 CSRF |
| 开发代理 | 真实回环 HTTP/WS 验证动态选路、编码路径、查询参数、请求体和 HMR；临时服务已关闭 |
| 类型与语法 | 低代码前端 `vue-tsc --noEmit` 通过；相关 Python/Node 语法及暂存差异检查通过 |

隔离回归不等于真实浏览器验收。配套部署后仍需在本地入口和 38201/38202 验证实际登录、保存、退出及环境切换；使用获准的测试大屏，不修改现有业务大屏。

## 客户要部署包时，单独打包

在 PowerShell 执行（`v1.0.0` 是示例版本，每次换一个新版本号）：

```powershell
cd E:\789\lowcode
wsl -d Debian -- sh ./lowcode-server/deploy/standalone/build-release.sh v1.0.0
```

把 `E:\789\lowcode\releases\lowcode-v1.0.0.tar.gz` 和同名 `.sha256` 发给客户。包里自带镜像、Compose 和 [客户部署说明](../standalone/README.md)，不包含客户数据、本机私有配置或登录凭据。
