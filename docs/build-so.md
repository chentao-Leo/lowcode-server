# 后端 `.so` 构建

在后端仓库根目录运行。构建机需要 Python 3.8+ 和运行中的 Docker（含 Buildx）；Windows 上没有 Docker CLI 时，脚本会尝试使用默认 WSL 发行版里的 Docker。首次构建需要获取 Python 镜像、Alpine 编译工具和 Cython，宿主机不用安装 C 编译器。

| 命令 | 目标 | 默认产物目录 |
| --- | --- | --- |
| `python build.py normal` | Linux x86_64（`amd64`，默认） | `build/linux-amd64/` |
| `python build.py arm` | Linux ARM64（`aarch64`） | `build/linux-arm64/` |
| `python build.py both` | 分别构建上述两个目标 | 上述两个目录 |

Windows 下也可用 `py -3` 代替 `python`。不在目标架构机器上构建时，Buildx 必须有对应架构的构建节点，或支持 QEMU 仿真。可用 `docker buildx inspect --bootstrap` 查看当前构建器，也可以设置 `BUILDX_BUILDER` 选择已配置好的构建器。

构建不会修改源码，也不会覆盖已有产物。重新构建请换一个根目录，例如 `python build.py both --output build/v2`。如需换镜像源，可用 `--python-image` 指定同版本、支持目标架构的 `python:3.12-alpine3.23` 镜像。

## 运行产物

- 将目标架构的整个产物目录放到部署机器。它包含 `lowcode_api/`（所有业务逻辑均为 `.so`，唯一的 `.py` 是保留 `python -m lowcode_api.cli` 的启动包装）、`docs/openapi.json` 和 `requirements.lock`。
- 用现有部署同款的 **CPython 3.12 + Alpine 3.23（musl）** 运行；两种架构的文件不能混用，也不能直接在 Windows 或常规 glibc 发行版的 Python 下加载。运行时仍需要按 `requirements.lock` 安装依赖并配置原有的接入和 SQLite 路径，但不需要 Cython 或 C 编译器。
- 从产物根目录运行 `python -m lowcode_api.cli --help` 检查入口；实际初始化及启动仍使用原有的 `python -m lowcode_api.cli init` 和 `python -m uvicorn lowcode_api.app:app` 命令及原部署参数。本脚本只生成文件，不修改现有发布脚本，也不会部署、初始化数据库或生成镜像。
