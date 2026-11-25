# LowCode 部署说明

> **正常部署只需要：改 `auth.json`，执行 `sh start.sh`。**
>
> 文中的 `example.com`、`192.168.1.10`、`v1.0.0` 都是**示例**，部署时请换成现场的真实值。

## 1. 部署前准备

服务器需要：

- Linux amd64；
- Docker Engine；
- 支持 `--wait` 的 Docker Compose；
- 当前账号可以执行 Docker 命令。

不需要安装 Node.js、Python 或单独的数据库。部署包已经包含前端、后端和离线 Docker 镜像。

现有业务系统需要提供：

- 查询当前登录用户的接口；
- `/lowcode/` 的 Nginx 或网关入口。

## 2. 解压部署包

以下文件名是**示例**：

```sh
tar -xzf lowcode-v1.0.0.tar.gz
cd lowcode-v1.0.0
```

如果已经是解压后的目录，直接进入该目录即可。

## 3. 修改 `auth.json`

打开部署包目录下的 `auth.json`。同源网关正常情况下只需要填写会话查询地址：

```json
{
  "session_url": "http://project-api:9000/api/current-user"
}
```

上面是填写格式的**示例**，不能直接照抄。

| 配置项 | 填写内容 |
| --- | --- |
| `session_url` | 现有业务系统查询登录状态的接口，不是账号密码登录接口 |
| `site_origin` | 可选：额外指定允许的浏览器来源；同源网关可不填 |

`session_url` 需要使用 GET、接收现有登录 Cookie、返回 JSON，并且能被 LowCode 容器访问。

网关应将浏览器访问时的 `Host` 原样转发给低代码。需要显式指定允许的来源时，例如浏览器地址是：

```text
https://app.example.com:8443/#/home
```

则填写：

```json
"site_origin": "https://app.example.com:8443"
```

不要把 `/#/home` 写进去。

默认返回格式可以参考下面的**示例**：

```json
{
  "login_status": true,
  "status": true,
  "data": {
    "id": 12,
    "username": "张三",
    "role": "publisher"
  }
}
```

默认角色权限：`viewer` 只能查看，`editor` 可以保存，`publisher` 可以发布。

### 如果接入的是 CSM

`session_url` 指向当前环境的 CSM `/system/lowcode/auth-check/`。该接口沿用融合引擎的 Cookie 验证及响应格式，并保留低代码原有的 `publisher` 和 `viewer` 角色。登录与接口回查必须使用同一套 CSM 会话。

如果字段或角色名称不同，请看 `README-advanced.md`。

## 4. 配置 `/lowcode/` 入口

如果 Nginx 和 LowCode 在同一台服务器上，可以使用下面的配置。地址是同机部署的**示例**：

```nginx
location = /lowcode {
    return 302 /lowcode/;
}

location /lowcode/ {
    proxy_pass http://127.0.0.1:18080/;
    proxy_set_header Host $http_host;
    proxy_set_header Cookie $http_cookie;
}
```

请保留 `proxy_pass` 末尾的 `/` 和 Cookie 配置。修改后重新加载 Nginx。

如果 Nginx 在另一台服务器，需把 `127.0.0.1:18080` 改成 LowCode 服务器的实际地址。

## 5. 启动

在部署包目录执行：

```sh
sh start.sh
```

脚本会自动导入镜像、生成配置、创建或检查数据库目录，并通过 Docker Compose 启动初始化、后端和前端服务。

不需要再手动执行 `docker load` 或 `docker compose up`。

## 6. 验证

登录现有业务系统后打开：

```text
/lowcode/
```

确认：

- 页面可以打开；
- 登录用户可以被识别；
- 页面可以保存并重新打开；
- 页面可以发布；
- 只读用户不能保存和发布。

## 7. 常用命令

```sh
sh manage.sh status   # 查看服务状态
sh manage.sh logs     # 查看日志
sh manage.sh check    # 检查数据库和配置
sh backup.sh          # 备份数据库
sh manage.sh stop     # 停止服务
```

## 8. 数据和升级

默认数据库文件：

```text
/srv/lowcode/data/lowcode.sqlite3
```

升级时请保留数据目录以及部署目录下的 `auth.json`、`.env`、`lowcode-config.js`。不要复制其他项目的数据库或配置文件。

## 9. 只有特殊情况才看这里

- 登录接口字段或角色名称不同：看 `README-advanced.md`；
- Nginx 在 Docker 中：需要填写现有 Docker 网络名；
- 端口 `18080` 被占用：需要在 `auth.json` 中指定新端口，并同步修改 Nginx；
- 登录接口不是 GET + Cookie + JSON：需要额外做接口适配。

遇到问题时先执行：

```sh
sh manage.sh status
sh manage.sh logs
```

## 给部署人员的最短版本

```text
1. 解压部署包。
2. 修改 auth.json 中的 session_url；需要额外指定允许来源时再配置 site_origin。
3. 在现有系统 Nginx 中增加 /lowcode/ 代理。
4. 执行 sh start.sh。
5. 登录现有系统，访问 /lowcode/ 验证。
```
