#!/bin/sh
# 在构建机生成离线发行包；客户只需发行包，无需源码、Node 或 Python 环境。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SERVER=$(CDPATH= cd -- "$DIR/../.." && pwd)
version=${1:-session-20261117-r2}
output=${2:-"$SERVER/../releases/lowcode-$version"}
frontend=${3:-"$SERVER/../lowcode"}
case "$version" in ''|*[!a-zA-Z0-9_.-]*) echo '发行版本只能包含字母、数字、点、连字符和下划线。' >&2; exit 2;; esac
command -v docker >/dev/null || { echo '构建机需要 Docker。' >&2; exit 1; }
if ! docker compose version >/dev/null 2>&1; then
  docker-compose version >/dev/null 2>&1 || { echo '未找到 Docker Compose。' >&2; exit 1; }
fi
[ ! -e "$output" ] || { echo '输出目录已存在，未覆盖。请换一个明确版本或新目录。' >&2; exit 1; }
[ ! -e "$output.tar.gz" ] || { echo '压缩包已存在，未覆盖。请换一个明确版本或新目录。' >&2; exit 1; }
[ -f "$frontend/package-lock.json" ] || { echo '未找到低代码前端源码和锁文件。' >&2; exit 1; }
api_image="lowcode-api:$version"
web_image="lowcode-web:$version"
if [ "${LOWCODE_SKIP_BUILD:-0}" != 1 ]; then
  docker build --build-arg "PYTHON_IMAGE=${PYTHON_IMAGE:-python:3.12-alpine3.23}" -t "$api_image" "$SERVER"
  if [ "${LOWCODE_PREBUILT_FRONTEND:-0}" = 1 ]; then
    for file in index.html simulator.html materials/manifest.json; do
      [ -f "$frontend/dist/$file" ] || { echo '预构建 dist 不完整。' >&2; exit 1; }
    done
    docker build --build-arg "NGINX_IMAGE=${NGINX_IMAGE:-nginx:1.27-alpine}" \
      -f "$DIR/Dockerfile.web-dist" -t "$web_image" "$frontend/dist"
  else
    docker build --build-arg "NODE_IMAGE=${NODE_IMAGE:-node:22-bookworm-slim}" \
      --build-arg "NGINX_IMAGE=${NGINX_IMAGE:-nginx:1.27-alpine}" \
      -f "$DIR/Dockerfile.web" -t "$web_image" "$frontend"
  fi
fi
docker image inspect "$api_image" "$web_image" >/dev/null
api_arch=$(docker image inspect --format '{{.Architecture}}' "$api_image")
web_arch=$(docker image inspect --format '{{.Architecture}}' "$web_image")
[ "$api_arch" = "$web_arch" ] || { echo '前后端镜像架构不一致，禁止打包。' >&2; exit 1; }
mkdir -p -- "$output/presets"
for file in compose.yaml compose.host-network.yaml nginx.conf manage.sh configure.py start.sh backup.sh README.md auth.example.json lowcode-config.example.js; do
  cp "$DIR/$file" "$output/$file"
done
# 客户直接编辑这一份；校验清单只收录不可变模板，不校验客户编辑后的配置。
cp "$DIR/auth.example.json" "$output/auth.json"
cp "$DIR/presets/"*.json "$output/presets/"
sed -e "s|^LOWCODE_API_IMAGE=.*|LOWCODE_API_IMAGE=$api_image|" \
    -e "s|^LOWCODE_WEB_IMAGE=.*|LOWCODE_WEB_IMAGE=$web_image|" \
    "$DIR/.env.example" > "$output/.env.example"
docker save --output "$output/images.tar" "$api_image" "$web_image"
# 用已构建的 Python 镜像读取导出包，不要求构建机或客户另装 Python。
# config 摘要来自归档内容，兼容 load 后只返回 config ID 的旧 Docker。
output_absolute=$(CDPATH= cd -- "$output" && pwd)
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -v "$output_absolute/images.tar:/images.tar:ro" \
  -v "$DIR/image-lock.py:/image-lock.py:ro" \
  "$api_image" python /image-lock.py /images.tar \
  "$api_image" "$(docker image inspect --format '{{.Id}}' "$api_image")" \
  "$web_image" "$(docker image inspect --format '{{.Id}}' "$web_image")" > "$output/images.lock"
printf 'version=%s\narchitecture=%s\n' "$version" "$api_arch" > "$output/release.txt"
(cd "$output" && sha256sum images.tar images.lock release.txt .env.example compose.yaml compose.host-network.yaml nginx.conf manage.sh configure.py start.sh backup.sh README.md auth.example.json lowcode-config.example.js presets/*.json > SHA256SUMS)
tar -czf "$output.tar.gz" -C "$(dirname -- "$output")" "$(basename -- "$output")"
(cd "$(dirname -- "$output")" && sha256sum "$(basename -- "$output").tar.gz" > "$(basename -- "$output").tar.gz.sha256")
echo "离线包已生成：$output 和 $output.tar.gz（$api_arch）。不包含数据库和实际现有系统配置。"
