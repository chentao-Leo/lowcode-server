# 内网 163 怎么更新低代码

打开 **Windows PowerShell**（提示符以 `PS` 开头），复制下面对应的一条命令。改了哪端就发哪端。脚本会自动生成版本号、构建并上传镜像，再更新 163 上选中的服务，不用手改 `.env`，也不用登录服务器再输一遍命令。

## 只改了前端：更新开发环境 38201

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side web
```

这条命令会先执行 `npm run build`，再把生成的 `dist` 装进 `lowcode-web` 镜像，上传并更新开发前端。看到 `Published ... to dev` 后，在 [38201 的 CSM 低代码](https://172.30.1.163:38201/lowcode/designer/) 验证。

## 只改了后端：更新开发环境 38201

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side api
```

这条命令从后端源码构建 `lowcode-api` 镜像，上传并更新开发 API。看到 `Published ... to dev` 后，在 [38201 的 CSM 低代码](https://172.30.1.163:38201/lowcode/designer/) 验证。如果两端都改了，先执行后端命令，再执行前端命令。

## 开发验证通过后：更新发布环境 38202

复制对应的一条。它会使用 **38201 当前正在运行的版本**，不用重新构建或上传。执行前确认开发环境上当前跑的就是你刚验证过的版本。

前端：

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side web -Environment release
```

后端：

```powershell
& 'E:\789\lowcode\lowcode-server\deploy\internal\publish.ps1' -Side api -Environment release
```

看到 `Published ... to release` 后，到 [38202 的 CSM 低代码](https://172.30.1.163:38202/lowcode/designer/) 验证。同一个环境如果报错，先看终端的报错和回退结果，再运行下一条命令。

开发命令使用本机 WSL Debian 的 Docker 和已配置的 163 SSH 登录。日常传输的是单个镜像文件，客户需要交付时才用 [`build-release.sh`](../standalone/build-release.sh) 生成整套 `.tar.gz`。
