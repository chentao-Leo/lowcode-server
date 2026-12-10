# LowCode All-in-One 单容器交付说明

使用单容器镜像（`supervisord` + 内置 Nginx + Uvicorn TCP `127.0.0.1:8000`，不使用 `api.sock`）和单服务 `docker-compose.yml` 独立启动 LowCode。

## 交付目录结构

- `docker-compose.yml`：单服务编排配置（`lowcode`）
- `load_images.sh`：导入离线镜像、校验 `SHA256SUMS`、初始化运行时密钥与数据目录
- `.env`：宿主机映射端口配置（默认 `LOWCODE_HTTP_PORT=18080`）
- `env/lowcode_backend.env`：运行模式配置（仅含安全默认值，不含真实密钥）
- `env/.runtime.env`：由 `load_images.sh` 自动生成的服务密钥（不随交付包分发）
- `env/.htpasswd`：单机模式账号文件（由 `load_images.sh --local-user` 生成）
- `iso/`：离线单容器镜像 `lowcode-allinone.tar` 及 `SHA256SUMS`
- `data/`：安装时创建，存放 `lowcode.sqlite3`，升级时保留

## 部署步骤

### 1. 解包与导入镜像

```bash
tar -zxf @ARCHIVE@
cd lowcode-allinone
sh ./load_images.sh
```

### 2. 对接模式启动（推荐对接 CSM 或其他产品）

1. 编辑 `env/lowcode_backend.env`，在 `LOWCODE_PROJECT_BASE_URL` 填入对方后端基地址（不加接口路径），例如：
   ```env
   LOWCODE_PROJECT_BASE_URL=http://127.0.0.1:8080
   ```
   容器启动时会自动启用内置 `lowcode.noauth.conf`。
2. 按需修改 `.env` 中的 `LOWCODE_HTTP_PORT`。
3. 启动服务：
   ```bash
   docker compose up -d
   ```

### 3. 单机模式启动（Nginx Basic Auth）

1. 保持 `env/lowcode_backend.env` 中 `LOWCODE_PROJECT_BASE_URL=` 为空（容器启动时自动启用 `lowcode.conf`）。
2. 初始化单机账号（密码至少 12 位，交互输入不落历史记录）：
   ```bash
   sh ./load_images.sh --local-user admin
   ```
3. 启动服务：
   ```bash
   docker compose up -d
   ```

> 若系统使用旧版 `docker-compose` 命令，将上述 `docker compose` 替换为 `docker-compose`。

## 访问与健康检查

- 默认访问地址（本机）：`http://127.0.0.1:18080/`
- 容器健康检查：`http://127.0.0.1/health`（仅允许容器环回访问，对应内部 Uvicorn `http://127.0.0.1:8000/health`）
- 服务异常兜底页：内置 `/lowcode_50x.html`

## 纯净发版导出（仅构建机使用）

在后端仓库根目录通过 WSL / Linux 执行：

```bash
# 自动调用 build.py 编译 amd64 .so + 整合前端 dist/ + 构建单容器镜像并导出
sh deploy/allinone/build-release.sh v1.0.0 amd64

# 如已通过 build.py 编译好目标架构 .so，可直接复用
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-amd64" sh deploy/allinone/build-release.sh v1.0.0 amd64

# 仅做前端/后端/构建上下文纯净性与配置静态校验（不执行 Docker build）
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-amd64" sh deploy/allinone/build-release.sh --check-only v1.0.0 amd64
```
