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

看到 `Published ... to dev` 后，从开发 CSM 当前入口打开 `/lowcode/designer/` 验证；端口和协议以当前 CSM 网关为准。如果两端都改了，先发后端，再发前端。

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

看到 `Published ... to release` 后，从测试 CSM 当前入口打开 `/lowcode/designer/` 验证；端口和协议以当前 CSM 网关为准。

163 从 `/srv/lowcode-csm-internal/files/dev` 和 `/srv/lowcode-csm-internal/files/release` 读取文件。容器仍复用固定的 Nginx 和 Python 运行环境；日常更新不用自己构建镜像、编写 Compose、登录服务器或打客户包。命令使用 `-Server` 或 `LOWCODE_DEPLOY_SERVER` 指定本次允许操作的服务器 SSH 地址；不要把服务器地址写入脚本。

## 网关转发配置

`38201` 和 `38202` 的网关通过 Docker 容器名直连各自的低代码前端和 API。前端与 API 都加入对应 `.env` 中的 `LOWCODE_HOST_NETWORK`，同时保留低代码私网。现有 `/lowcode/designer/`、`/lowcode-api/api/v1/` 和旧图片路径继续使用；宿主机不再发布独立的低代码端口；入口由当前 CSM 网关转发。

网关配置模板为 `gateway.routes.conf`。开发网关用 `lowcode-dev` 替换 `__LOWCODE_PROJECT__`，对应 `/cubesec/develop/CSM/nginx/conf.d/lowcode-dev-routes.inc`；发布网关用 `lowcode-release` 替换，对应 `/cubesec/release/CSM/nginx/conf.d/lowcode-test-routes.inc`。修改时先备份当前片段，分别在 `nginx-csm-dev`、`nginx-csm` 容器内运行 `nginx -t`，通过后再平滑重载，如果要回到经过旧端口的转发，须先恢复带端口映射的 Compose 配置并重建对应的 `web`，然后恢复旧网关片段。普通前后端发布不需要改网关或迁移 SQLite。

## Cookie 接入检查

日常使用从对应环境的 CSM 入口进入。网关继续按部署转发设计器和低代码 API；低代码 API 将 Cookie 交给 `auth.json` 的 `session_url`，由该环境的 CSM `/system/lowcode/auth-check/` 判断登录和权限。管理员配置同一个登录环境对应的 `session_url`，保留现有接入标识及 SQLite；同源网关无需固定 `site_origin`，需要额外允许来源时再配置。直接使用这个入口时，无须启动本机的 CSM 或低代码源码。

本地运行 CSM 前端和后端时，前端代理连接本地 CSM；低代码页面和 API 按本地 CSM 识别的环境转发到对应网关。由于本地和服务器的 CSM 会话可能独立，本地代理先让本地 CSM 验证登录及权限，再为本次 API 请求附加短期证明，服务器 CSM 验证后返回身份。服务器直接访问仍使用本环境的 CSM Cookie。用同一个 `localhost` 域名打开不同端口时，浏览器会共用 Cookie；不要通过不同端口同时连接两套 CSM 登录环境。

升级时确认 dev/release 各自的低代码 `auth.json` 已有 `session_url`（或已有 `LOWCODE_AUTH_CHECK_URL`），不再使用应用内默认回查地址。CSM 测试环境如使用编译的低代码视图，按现有构建和重载流程更新。升级后从各自的 CSM 入口验证登录、只读权限和测试大屏的保存、重读与退出。

## 客户要部署包时，单独打包

在 PowerShell 执行（`v1.0.0` 是示例版本，每次换一个新版本号）：

```powershell
cd E:\789\lowcode
wsl -d Debian -- sh ./lowcode-server/deploy/standalone/build-release.sh v1.0.0
```

把 `E:\789\lowcode\releases\lowcode-v1.0.0.tar.gz` 和同名 `.sha256` 发给客户。包里自带镜像、Compose 和 [客户部署说明](../standalone/README.md)，不包含客户数据、本机私有配置或登录凭据。
