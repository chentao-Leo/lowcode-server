# LowCode 高级部署配置

> 正常部署请先看同目录的 README.md。本文件只处理登录接口字段不同、Docker 网络、端口、数据目录和升级等特殊情况。
>
> 文中的地址、网络名和角色名都是示例，部署时请替换成现场的实际值。

## 1. 解压，编辑一份配置

把示例中的 `v1.0.0` 换成收到的包的版本号：

```sh
tar -xzf lowcode-v1.0.0.tar.gz
cd lowcode-v1.0.0
```

用文本编辑器打开**当前解压目录的 `auth.json`**。里面的 `_comment` 是中文说明，可以保留。JSON 不支持 `//` 注释；请保留双引号、逗号和括号。

一般只需要核对这两个地址：

```json
{
  "session_url": "http://192.168.1.10:9000/system/lowcode/auth-check/",
  "site_origin": "http://192.168.1.10:8080"
}
```

| 配置项 | 填什么 | 例子说明 |
| --- | --- | --- |
| `session_url` | 现有系统的**登录状态查询接口**，低代码容器要能访问；使用 Cookie、GET、JSON | `http://192.168.1.10:9000/system/lowcode/auth-check/` 是例子，改成实际接口 |
| `site_origin` | 浏览器访问现有系统的协议、IP或域名、端口，**不带页面路径** | 地址栏为 `https://app.example.com:8443/#/home` 时，填 `https://app.example.com:8443`；多个正式入口可填字符串数组 |

Cookie 自动携带，不用填写 Cookie 名。`session_url` 查询现有登录状态，和提交账号密码的登录接口用途不同。

`site_origin` 和 `session_url` 都使用当前部署的实际地址。其余配置按需要增加。

默认识别下面这种返回；字段一致时不用配置映射：

```json
{
  "login_status": true,
  "status": true,
  "data": {"id": 12, "username": "张三", "role": "publisher"}
}
```

`login_status` 表示已登录，`status` 表示允许进入低代码。两项都为 `true` 才放行。`data.role` 可是一个角色字符串，也可是角色数组。默认权限：`viewer` 只能查看，`editor` 可查看和保存，`publisher` 可查看、保存和发布；其他角色拒绝。

有些宿主接口直接返回角色 ID，例如 `data.role: "1"`、`data.role_name: "管理员"`。这时按角色 ID 配置权限：

```json
{
  "session_url": "http://project-api:9000/api/current-user",
  "site_origin": "http://project.example:8080",
  "role_scopes": {
    "1": ["screens:read", "screens:write", "screens:publish"],
    "4": ["screens:read"]
  },
  "readonly_roles": ["4"]
}
```

`role_name` 只用于显示，LowCode 实际按 `role` 对照 `role_scopes`，因此宿主无需为了低代码修改自己的角色格式。

## 2. 在现有系统增加访问入口

现有系统需要有能根据 Cookie 查询登录状态的接口；已有接口直接复用，字段不同按后文映射。没有这样的接口时，由系统开发人员补一个查询路由，复用已有登录逻辑。

在现有系统 Nginx 对应的 `server { ... }` 中增加下面的代理；已有低代码规则时不重复添加。下面适用于 **Nginx 直接运行在低代码所在服务器上**：

```nginx
location = /lowcode { return 302 /lowcode/; }
location /lowcode/ {
    proxy_pass http://127.0.0.1:18080/;
    proxy_set_header Host $http_host;
    proxy_set_header Cookie $http_cookie;
}
```

`/lowcode/` 是推荐访问路径，可以沿用。`127.0.0.1:18080` 是同机默认地址；保留 `proxy_pass` 末尾的 `/` 和两行 `proxy_set_header`。由负责 Nginx 的人员检查并重新加载配置，然后在现有系统菜单里添加 `/lowcode/`。

Nginx 在容器内时，`127.0.0.1` 指向该容器，应使用后文 `deploy.network` 连接已有网络，并把代理地址改为 `http://lowcode-web:80/`。Nginx 在另一台服务器时，改成低代码服务器的内网 IP 和端口，同时配置 `deploy.bind`。登录 Cookie 的路径要覆盖 `/lowcode/`；已有 HTTPS 入口沿用原证书。

## 3. 一条命令启动

```sh
sh start.sh
```

脚本会校验并导入离线镜像、生成内部配置和随机密钥、创建或核验 SQLite、启动全部低代码服务。客户不需要安装 Python、Node 或单独的数据库。配置有错误时会在停止旧低代码服务前报出具体原因；已有数据库也会先通过临时副本核验结构和项目标识，失败时保留原服务运行。

登录现有系统后打开 `/lowcode/`，检查页面加载、保存、重新打开和发布。接口变更或换部署环境后，应重新验证这些操作及只读账号权限。

```sh
sh manage.sh status     # 查看服务状态
sh manage.sh logs       # 查看最近日志
sh manage.sh check      # 检查 SQLite 和项目标识
sh backup.sh            # 备份数据库，并显示文件位置
sh manage.sh stop       # 停止低代码
```

数据库是 SQLite，默认文件为 `/srv/lowcode/data/lowcode.sqlite3`。停止或替换容器不删除数据。升级时保留原数据目录、`auth.json`、内部 `.env` 和 `lowcode-config.js`；新版本启动会沿用原密钥、项目标识和数据位置。不要把另一项目的 `.env` 或数据库复制过来使用。

## 返回字段不同才看这里

假设另一个系统返回：

```json
{
  "isLogin": true,
  "allowed": true,
  "user": {"uid": 12, "name": "张三", "roles": ["管理员"]}
}
```

在同一个 `auth.json` 中增加以下内容；原来的 `session_url`、`site_origin` 保留：

```json
{
  "session_url": "http://192.168.1.10:9000/api/current-user",
  "site_origin": "http://192.168.1.10:8080",
  "mapping": {
    "logged_in": {"path": "isLogin", "equals": true},
    "success": {"path": "allowed", "equals": true},
    "user_id": "user.uid",
    "username": "user.name",
    "roles": "user.roles"
  },
  "role_scopes": {
    "管理员": ["screens:read", "screens:write", "screens:publish"],
    "编辑人员": ["screens:read", "screens:write"],
    "查看人员": ["screens:read"]
  }
}
```

| 字段 | 含义 |
| --- | --- |
| `mapping.logged_in` | 从哪里读取“已登录”；`path` 是字段路径，`equals` 是表示成功的准确值 |
| `mapping.success` | 从哪里读取“允许访问低代码”；规则同上 |
| `mapping.user_id` | 用户唯一编号的字段路径 |
| `mapping.username` | 用户名的字段路径 |
| `mapping.roles` | 用户角色的字段路径，支持单个角色或数组 |
| `role_scopes` | 左边填写接口实际返回的角色；右边列出该角色允许的操作 |

`screens:read` 是查看，`screens:write` 是保存，`screens:publish` 是发布。写了 `role_scopes` 就用这整张映射表替换默认表，实际需要的角色都要列出；角色为空或未知时拒绝访问。只改少数字段时，`mapping` 只写不同的项即可。`true`、`1`、`"true"` 含义不同，`equals` 要和实际返回值及类型一致。

需要保证某个角色始终只读时，可再加 `"readonly_roles": ["查看人员"]`。需要调查询超时时，可加 `"timeout_seconds": 5`（0.1～15 秒）。这套配置适用于 Cookie、GET、JSON 的登录状态查询接口；POST、Bearer 或加密响应等不同协议需要单独适配，不能只修改字段映射。

现有系统续期 Cookie 时，默认保留它原来的合法路径（`Path`）和与当前访问主机匹配的域名范围（`Domain`），一般不需要额外配置。原接口没有提供 `Path` 时使用 `/`。只有部署代理要求改路径时，才在 `auth.json` 增加 `"set_cookie_path": "/"`；这里的 `/` 是例子，应按原系统 Cookie 的实际路径填写，并确认覆盖登录入口和低代码入口。显式设置后，会覆盖原接口返回的 `Path`。

## 端口或网络不同才看这里

仍然编辑同一个 `auth.json`，增加可选的 `deploy`；没有特殊要求就不写：

```json
{
  "session_url": "http://project-api:9000/api/current-user",
  "site_origin": "https://app.example.com",
  "deploy": {
    "network": "project-network",
    "bind": "127.0.0.1",
    "port": 18080
  }
}
```

| 配置项 | 什么时候改 | 默认值 |
| --- | --- | --- |
| `deploy.network` | 现有后端或 Nginx 在 Docker 网络中，填写它**已经存在**的网络名；脚本只连接，不创建或修改这个网络 | 空字符串 |
| `deploy.bind` | Nginx 在另一台机器时，填本机内网 IP；同机或同网络代理通常不用改 | `127.0.0.1` |
| `deploy.port` | 默认端口被占用时改，填写 1024～65535 的整数；Nginx 代理地址也同步改 | `18080` |
| `deploy.data_dir` | **首次部署**需要指定 SQLite 专用目录时填；已有实例禁止通过这个字段切换数据库位置 | `/srv/lowcode/data`；首次修改项目名时随之变为 `/srv/<项目名>/data` |
| `deploy.project_name` | **首次部署**同一服务器要运行多个独立实例时填，用小写英文、数字、连字符或下划线；入口代理容器别名随之变为 `<项目名>-web` | `lowcode` |

已有实例的项目名、数据目录和数据 namespace 必须保持一致。网络或端口调整后，再执行 `sh start.sh`。脚本只管理当前低代码实例；不重启现有系统，不清理其他镜像或服务。

`/lowcode/health` 只检查服务与数据库是否正常，不能代替登录、权限、保存和发布验收。登录失效时回现有系统重新登录；启动失败时查看脚本提示及日志。
