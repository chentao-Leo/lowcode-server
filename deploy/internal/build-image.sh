#!/bin/sh
# 只构建选中的一端，再把镜像导出给 163 的 docker load 使用。
set -eu

DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SERVER=$(CDPATH= cd -- "$DIR/../.." && pwd)
side=${1:-}
tag=${2:-}
usage() { echo '用法：sh deploy/internal/build-image.sh web|api <新版本号>' >&2; exit 2; }
[ "$#" -eq 2 ] || usage
case "$side" in web|api) ;; *) usage ;; esac
case "$tag" in ''|[._-]*|*[!a-zA-Z0-9_.-]*) usage ;; esac
[ "${#tag}" -le 128 ] || usage
command -v docker >/dev/null || { echo '请在有 Docker 的 WSL 或 Linux 中运行。' >&2; exit 1; }

# 按版本分开保存，避免覆盖已在使用的镜像文件。
image="lowcode-$side:$tag"
output_dir="$SERVER/../releases/internal-images"
output="$output_dir/lowcode-$side-$tag.tar"
[ ! -e "$output" ] || { echo "镜像文件已存在：$output。请换一个版本号。" >&2; exit 1; }

case "$side" in
  web)
    # 用本地 npm 生成的 dist；只需要 Nginx 镜像，不在 Docker 里再次安装 Node 依赖。
    dist="$SERVER/../lowcode/dist"
    for file in index.html simulator.html materials/manifest.json; do
      [ -f "$dist/$file" ] || { echo '缺少前端产物，请先在 lowcode 仓库执行 npm run build。' >&2; exit 1; }
    done
    docker build --platform linux/amd64 --provenance=false --build-arg "NGINX_IMAGE=${NGINX_IMAGE:-nginx:1.27-alpine}" \
      -f "$SERVER/deploy/standalone/Dockerfile.web-dist" -t "$image" "$dist"
    ;;
  api)
    # API 从后端源码构建，SQLite 和服务器配置保留在 163 上。
    docker build --platform linux/amd64 --provenance=false -t "$image" "$SERVER"
    ;;
esac

mkdir -p -- "$output_dir"
tmp=$(mktemp "$output.tmp.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' HUP TERM
docker save -o "$tmp" "$image"
mv -T --no-clobber -- "$tmp" "$output"
[ ! -e "$tmp" ] || { echo "镜像文件已存在，未覆盖：$output" >&2; exit 1; }
printf '镜像：%s\n传到 163 的文件：%s\n' "$image" "$output"
