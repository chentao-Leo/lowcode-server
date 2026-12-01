#!/bin/sh
# 像融合引擎一样导入离线镜像；只在本目录准备数据和单机账号，不启动任何服务。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd -- "$DIR"
die() { echo "$*" >&2; exit 1; }
case "$#:${1:-}" in 0:) ;; 2:--local-user) ;; *) die '用法：sh load_images.sh [--local-user 账号]';; esac
if [ "$#" -eq 2 ]; then
  case "$2" in ''|*[!a-zA-Z0-9_.@-]*) die '账号仅可包含字母、数字、下划线、点、@、连字符';; esac
  [ "${#2}" -le 64 ] || die '账号最多 64 个字符'
fi
[ -d env ] && [ ! -L env ] && [ ! -L data ] || die 'env/data 必须是当前交付目录下的普通目录'
for file in env/.runtime.env env/.htpasswd; do
  [ ! -L "$file" ] || die "不接受配置符号链接：$file"
done
mkdir env/.setup-lock 2>/dev/null || die '当前 LowCode 目录正在执行安装准备'
trap 'rmdir env/.setup-lock' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
need=$(cat iso/architecture)
actual=$(docker version --format '{{.Server.Arch}}')
[ "$need" = "$actual" ] || die "交付包架构为 $need，Docker 服务器为 $actual"
(cd iso && sha256sum -c SHA256SUMS)
docker load -i iso/lowcode-images.tar
api_image=$(cat iso/api-image)
web_image=$(cat iso/web-image)
docker image inspect "$api_image" "$web_image" >/dev/null || die '镜像导入后未找到交付版本'
# 不覆盖已有密钥或目录；已有数据库不允许隐式换密钥。
if [ ! -f env/.runtime.env ]; then
  [ ! -e data/lowcode.sqlite3 ] || die '已有数据库但缺少 env/.runtime.env，请先恢复原密钥'
  key=$(od -An -N48 -tx1 /dev/urandom | tr -d ' \n')
  [ "${#key}" -eq 96 ] || die '无法生成服务密钥'
  (umask 077; set -C; printf 'LOWCODE_SECRET_KEY=%s\n' "$key" > env/.runtime.env)
fi
if [ ! -e data ]; then
  # 由包内镜像创建专用目录；不更改已有目录的属主及权限。
  docker run --rm --network none --user 0:0 -v "$DIR:/install" "$api_image" \
    sh -ec 'mkdir -m 700 /install/data && chown 10001:10001 /install/data'
fi
[ -d data ] || die 'data 必须是专用目录'
docker run --rm --network none -v "$DIR/data:/data" "$api_image" \
  sh -ec 'test -r /data && test -w /data && test -x /data' || die 'data 目录必须允许 10001:10001 读写，请先核对目录'
if [ ! -f env/.htpasswd ]; then
  [ ! -e env/.htpasswd ] || die 'env/.htpasswd 必须为普通文件'
  (umask 027; set -C; : > env/.htpasswd)
fi
if [ "$#" -eq 2 ]; then
  # 密码只在终端内交互输入，不出现在命令行或 Compose 环境变量里。
  docker run --rm -it --network none --user 0:0 -v "$DIR/env:/config" "$api_image" \
    python -W ignore::DeprecationWarning -c '
import crypt, getpass, os, sys, tempfile
from pathlib import Path
username = sys.argv[1]
path = Path("/config/.htpasswd")
pw = getpass.getpass("LowCode password (at least 12 characters): ")
if len(pw) < 12 or pw != getpass.getpass("Repeat password: "):
    sys.exit("Password too short or confirmation did not match.")
result = crypt.crypt(pw, crypt.mksalt(crypt.METHOD_SHA512))
if not result or not result.startswith("$6$"):
    sys.exit("Unable to create password hash.")
# Compose 下一次启动会按文件路径挂载，原子替换，避免并发读取半行。
lines = [line for line in path.read_text().splitlines() if line.partition(":")[0] != username]
with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
    scratch = out.name
    try:
        out.write("\n".join([*lines, username + ":" + result]) + "\n")
        out.flush()
        os.fchown(out.fileno(), 0, 101)
        os.fchmod(out.fileno(), 0o640)
        os.replace(scratch, path)
    finally:
        if os.path.exists(scratch):
            os.unlink(scratch)
' "$2"
  echo '本机账号已配置；如服务已启动，重新创建 Web 容器以读取新账号文件。'
fi
echo '镜像和安装目录已就绪。请按 README.md 选择模式后执行 docker compose up -d。'
