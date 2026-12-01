# 构建 LowCode 离线包

先在前端仓库运行 `npm run build`。打包默认读取同级前端仓库的 `dist/`，也可通过 `LOWCODE_FRONTEND_DIST` 指定已验证的前端产物。

在后端仓库根目录执行。编译需要 Python 3.8+ 和 Docker Buildx；Windows 可用 `py -3` 调用 `build.py`，打包用 Linux 或 WSL。跨架构构建需要相应架构的节点或 QEMU 仿真。

```sh
# AMD64 客户包
python3 build.py normal --output build/v1.0.0
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-amd64" sh deploy/bundle/build-release.sh v1.0.0 amd64

# ARM64 客户包
python3 build.py arm --output build/v1.0.0
LOWCODE_SO_DIR="$PWD/build/v1.0.0/linux-arm64" sh deploy/bundle/build-release.sh v1.0.0 arm64
```

按目标架构任选一组命令。脚本不覆盖已有产物；要重打请换输出目录或版本。客户包的 `.so` 使用 CPython 3.12 + Alpine 3.23（musl），不能跨架构混用；唯一的后端 `.py` 是 `python -m lowcode_api.cli` 的启动包装。

内网如需整包部署，可用 `LOWCODE_BACKEND_FORMAT=source sh deploy/bundle/build-release.sh v1.0.0 amd64` 打源码包；日常更新按[内网说明](../deploy/internal/README.md)替换产物即可。离线包不包含数据库、账号、密钥或现场接入配置。启动方法见[交付 README](../deploy/bundle/README.md)，交付前在目标架构上验收。
