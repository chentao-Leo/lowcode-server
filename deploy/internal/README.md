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

只想检查低代码能否使用：按原流程启动本地 CSM，从菜单打开低代码，默认访问 163 上的低代码服务，需要连接内网。

- 修改前端：在低代码前端仓库运行 `npm run dev`；默认入口是 `http://127.0.0.1:5173/lowcode/`，其中的 API 请求会转给本机 8000。通过 CSM 联调本地前端时，改用 `npm run dev:csm`，并在启动 CSM 前端前设置 `$env:LOWCODE_DEV_FRONTEND_URL = 'http://127.0.0.1:5173'`。只覆盖前端时，API 仍使用当前 CSM 环境的低代码服务。
- 修改后端：在低代码后端仓库使用 Python 3.12 虚拟环境，安装 `requirements.lock` 中的依赖。准备本机专用的配置、密钥和 SQLite 目录，别用 163 的数据库联调。

```powershell
$env:LOWCODE_CONFIG_FILE = '本机私有 auth.json 的绝对路径'
$env:LOWCODE_DB_NAME = '本机低代码 SQLite 文件的绝对路径'
$env:LOWCODE_SECRET_KEY = '本机保留的至少 32 个字符随机密钥'
.\.venv\Scripts\python.exe -m lowcode_api.cli init
.\.venv\Scripts\python.exe -m uvicorn lowcode_api.app:app --host 127.0.0.1 --port 8000
```

联调真实登录时，通过接入系统的同源入口打开页面。开发 API 的请求与响应定义见 [OpenAPI](../../docs/openapi.json)。

## 客户要部署包时，单独打包

在 PowerShell 执行（`v1.0.0` 是示例版本，每次换一个新版本号）：

```powershell
cd E:\789\lowcode
wsl -d Debian -- sh ./lowcode-server/deploy/standalone/build-release.sh v1.0.0
```

把 `E:\789\lowcode\releases\lowcode-v1.0.0.tar.gz` 和同名 `.sha256` 发给客户。包里自带镜像、Compose 和 [客户部署说明](../standalone/README.md)，不包含客户数据、本机私有配置或登录凭据。
