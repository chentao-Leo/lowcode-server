"""使用 Docker 把后端业务模块编译为 Linux CPython 扩展。"""

import argparse
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent
PACKAGE = "lowcode_api"
PYTHON_IMAGE = "python:3.12-alpine3.23"
TARGETS = {"normal": "amd64", "arm": "arm64"}
ELF_MACHINE = {"amd64": 62, "arm64": 183}
ASSETS = ("docs/openapi.json", "requirements.lock")
CLI_SHIM = '''"""保留 `python -m lowcode_api.cli`；实际逻辑在编译扩展中。"""
from ._cli import main

if __name__ == "__main__":
    raise SystemExit(main())
'''

# 在与部署一致的 musl 环境编译；最终阶段只导出运行文件，不包含工具或源码。
DOCKERFILE = """\
ARG PYTHON_IMAGE=%s
FROM ${PYTHON_IMAGE} AS compiler
ARG TARGETARCH
RUN case "$TARGETARCH:$(apk --print-arch)" in amd64:x86_64|arm64:aarch64) ;; \\
    *) echo "Python base image does not match $TARGETARCH" >&2; exit 1 ;; esac \\
    && apk add --no-cache build-base \\
    && python -m pip install --no-cache-dir --only-binary=:all: Cython==3.2.4 setuptools==80.9.0
WORKDIR /src
COPY . .
RUN python build.py --_compile "$TARGETARCH" /out

FROM scratch
COPY --from=compiler /out/ /
""" % PYTHON_IMAGE


def compile_extensions(arch, output):
    """容器内调用：编译后端模块并验证产物的 ELF 架构。"""
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("构建需要 CPython 3.12。")

    from Cython.Build import cythonize
    from setuptools import Distribution, Extension

    with TemporaryDirectory(prefix="lowcode-cython-") as temp:
        work = Path(temp)
        modules = []
        for source in sorted((ROOT / PACKAGE).rglob("*.py")):
            relative = source.relative_to(ROOT)
            # CPython 不能通过 -m 执行扩展模块，改用扩展 + 无业务逻辑的入口。
            if relative == Path(PACKAGE, "cli.py"):
                relative = relative.with_name("_cli.py")
            staged = work / relative
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, staged)
            modules.append((".".join(relative.with_suffix("").parts), staged))
        if not modules:
            raise RuntimeError("未找到后端 Python 模块。")

        extensions = cythonize(
            [Extension(name, [str(path)], extra_link_args=["-s"]) for name, path in modules],
            # 保留 FastAPI、Pydantic 所需的 Python 注解和签名，不用注解推断 C 类型。
            compiler_directives={"language_level": 3, "binding": True, "annotation_typing": False},
        )
        command = Distribution({"ext_modules": extensions}).get_command_obj("build_ext")
        command.build_lib = str(output)
        command.build_temp = str(work / "objects")
        command.ensure_finalized()
        command.run()

        for name, _ in modules:
            extension = Path(command.get_ext_fullpath(name))
            with extension.open("rb") as binary:
                header = binary.read(20)
            # 两个目标都是小端 64 位 Linux；额外检查 e_machine，防止导出错架构。
            if (len(header) != 20 or header[:6] != b"\x7fELF\x02\x01"
                    or struct.unpack_from("<H", header, 18)[0] != ELF_MACHINE[arch]):
                raise RuntimeError(f"扩展不是目标架构 {arch} 的 ELF 文件：{extension.name}")

    (output / PACKAGE / "cli.py").write_text(CLI_SHIM, encoding="utf-8")
    for asset in ASSETS:
        destination = output / asset
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / asset, destination)


def docker_command():
    if docker := shutil.which("docker"):
        return [docker]
    if os.name == "nt" and (wsl := shutil.which("wsl")):
        # 本机未安装 Docker CLI 时，复用默认 WSL 发行版里的 Docker。
        return [wsl, "--", "docker"]
    raise RuntimeError("未找到 Docker；请安装并启动 Docker（需要 Buildx）。")


def export_extensions(docker, output, arch, python_image):
    # 使用独立的最小上下文，避免把 .env、数据库及其他无关文件交给构建器。
    with TemporaryDirectory(prefix=".compile-", dir=output.parent) as temp:
        work = Path(temp)
        context = work / "context"
        sources = (ROOT / PACKAGE).rglob("*.py")
        for source in [ROOT / "build.py", *(ROOT / asset for asset in ASSETS), *sources]:
            destination = context / source.relative_to(ROOT)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        (context / "Dockerfile").write_bytes(DOCKERFILE.encode("utf-8"))
        platform = f"linux/{arch}"
        # Docker 可能优先使用同名的本地单架构镜像。架构不匹配时强制解析远端清单。
        image = subprocess.run([
            *docker, "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", python_image,
        ], cwd=work, capture_output=True, check=False)
        pull = [] if image.stdout.strip() == platform.encode("ascii") else ["--pull"]
        print(f"正在构建 {platform} ...", flush=True)
        subprocess.run([
            *docker, "buildx", "build", *pull, "--platform", platform,
            "--build-arg", f"PYTHON_IMAGE={python_image}",
            "--output", "type=local,dest=artifact", "context",
        ], cwd=work, check=True)
        (work / "artifact").rename(output)
    print(f"构建完成：{output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="将后端编译为 Linux x86_64 或 ARM64 的 .so。")
    parser.add_argument("target", choices=[*TARGETS, "both"], nargs="?", default="normal",
                        help="normal：x86_64（默认）；arm：ARM64；both：分别构建两种")
    parser.add_argument("--output", type=Path, default=ROOT / "build",
                        help="产物根目录（默认：后端仓库的 build/）")
    parser.add_argument("--python-image", default=PYTHON_IMAGE,
                        help=f"构建用 Python 镜像，可换同版本镜像源（默认：{PYTHON_IMAGE}）")
    parser.add_argument("--_compile", nargs=2, metavar=("ARCH", "OUT"), help=argparse.SUPPRESS)
    args = parser.parse_args()

    try:
        if args._compile:
            arch, directory = args._compile
            compile_extensions(arch, Path(directory).resolve())
            return 0

        arches = TARGETS.values() if args.target == "both" else [TARGETS[args.target]]
        output_root = args.output.resolve()
        source_root = (ROOT / PACKAGE).resolve()
        if output_root == source_root or source_root in output_root.parents:
            raise RuntimeError(f"产物不能写入后端源码目录：{source_root}")
        outputs = [(arch, output_root / f"linux-{arch}") for arch in arches]
        for _, output in outputs:
            if output.exists() or output.is_symlink():
                raise RuntimeError(f"输出目录已存在，不会覆盖：{output}；请使用 --output 指定新的根目录。")
        docker = docker_command()
        output_root.mkdir(parents=True, exist_ok=True)
        for arch, output in outputs:
            export_extensions(docker, output, arch, args.python_image)
    except subprocess.CalledProcessError as exc:
        print(f"构建失败（Docker 退出码 {exc.returncode}）。请检查上方日志；"
              "跨架构构建需要对应架构的构建节点或 QEMU 仿真。", file=sys.stderr)
        return 1
    except (OSError, RuntimeError) as exc:
        print(f"构建失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
