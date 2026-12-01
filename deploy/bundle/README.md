# LowCode Docker Bundle

用离线镜像和 `docker-compose.yml` 独立启动 LowCode。

## 目录

- `web_backend/`：后端程序
- `frontend/`：前端页面和 Nginx 配置
- `env/`：运行配置
- `iso/`：离线 Docker 镜像
- `data/`：安装时创建，存放业务数据，升级时保留

## 部署

```bash
tar -zxf @ARCHIVE@
cd lowcode
./load_images.sh
```

启动（对接其他产品）：

1. 在 `env/lowcode_backend.env` 的 `LOWCODE_PROJECT_BASE_URL` 里只填对方后端基地址。
2. 按需修改 `.env`，执行 `docker-compose up -d`。

单机版启动：

1. `LOWCODE_PROJECT_BASE_URL` 留空。
2. 执行 `./load_images.sh --local-user admin`，按提示设置密码（至少 12 个字符）。这条命令也会加载镜像，单机安装可跳过前面的 `./load_images.sh`。
3. 执行 `docker-compose up -d`。

如果系统使用 Docker Compose 插件，将 `docker-compose` 换成 `docker compose`。

默认访问（服务器本机）：

```text
http://127.0.0.1:18080/
```

Basic 认证（单机）：

```text
用户名：admin
密码：安装时自行设置，无默认密码
```

如需改端口，修改当前目录下 `.env` 中的：

```env
LOWCODE_HTTP_PORT=18080
```
