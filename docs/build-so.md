# 构建 LowCode 单容器离线包

先在前端仓库运行 `npm run build`。打包默认读取同级前端仓库的 `dist/`，也可通过 `LOWCODE_FRONTEND_DIST` 指定已验证的前端产物。

在后端仓库根目录执行。编译需要 Python 3.8+ 和 Docker Buildx；Windows 可用 `py -3` 调用 `build.py`，打包使用 Linux 或 WSL。跨架构构建需要相应架构的节点或 QEMU 仿真。

```sh
# 方式一：由打包脚本自动调用 build.py 编译 .so 并导出单容器离线包
sh deploy/allinone/build-release.sh v1.0.0 amd64
sh deploy/allinone/build-release.sh v1.0.0 arm64

# 方式二：先运行 build.py 编译 .so，再通过 LOWCODE_SO_DIR 复用产物导出
python3 build.py normal --output build/v1.0.0
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-amd64" sh deploy/allinone/build-release.sh v1.0.0 amd64

python3 build.py arm --output build/v1.0.0
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-arm64" sh deploy/allinone/build-release.sh v1.0.0 arm64

# 仅做前端/后端/构建上下文纯净性与配置静态校验（不执行 Docker 构建）
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-amd64" sh deploy/allinone/build-release.sh --check-only v1.0.0 amd64
```

按目标架构任选对应命令。脚本默认输出到 `build/allinone-releases/lowcode-allinone-<version>-<arch>`（可通过 `LOWCODE_BUNDLE_OUTPUT` 指定），且不覆盖已有产物；要重打请换输出目录或版本。

离线包采用 All-in-One 单容器镜像（`supervisord` + 内置 Nginx + Uvicorn `127.0.0.1:8000`），后端仅交付已编译 `.so`（CPython 3.12 + Alpine 3.23 / musl，不能跨架构混用），唯一的后端 `.py` 是 `python -m lowcode_api.cli` 的启动包装。离线包不包含数据库、账号、密钥或现场接入配置。

内网日常更新按[内网说明](../deploy/internal/README.md)替换产物即可。单容器离线包的导入、单机启动与按需对接方法见[交付 README](../deploy/allinone/README.md)，交付前在目标架构上验收。
