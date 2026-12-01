#!/bin/sh
# 构建/打包机脚本，客户无需执行。本包不包括业务数据库及现场鉴权凭据。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SERVER=$(CDPATH= cd -- "$DIR/../.." && pwd)
die() { echo "$*" >&2; exit 1; }
[ "$#" -eq 2 ] || die '用法：sh build-release.sh VERSION amd64|arm64'
version=$1 arch=$2
case "$version" in ''|*[!a-zA-Z0-9_.-]*|[.-]*) die '版本必须由字母、数字、点、连字符和下划线组成，并以字母或数字开头';; esac
case "$arch" in amd64) machine='62 0';; arm64) machine='183 0';; *) die '架构仅支持 amd64 或 arm64';; esac
kind=${LOWCODE_BACKEND_FORMAT:-so}
out=${LOWCODE_BUNDLE_OUTPUT:-"$SERVER/../releases/lowcode-$version-$arch-$kind"}
dist=${LOWCODE_FRONTEND_DIST:-"$SERVER/../lowcode/dist"}
for p in "$out" "$out.tar.gz" "$out.tar.gz.sha256"; do
  [ ! -e "$p" ] && [ ! -L "$p" ] || die "输出已存在，不会覆盖：$p"
done
for file in index.html simulator.html materials/manifest.json; do
  [ -s "$dist/$file" ] || die "前端产物不完整：$file"
done
case "$kind" in
  so)
    backend=${LOWCODE_SO_DIR:?请先用 build.py 生成当前源码的目标架构产物，设置 LOWCODE_SO_DIR}
    [ -f "$backend/lowcode_api/cli.py" ] && [ ! -e "$backend/lowcode_api/app.py" ] || die '后端必须为已编译产物目录'
    [ -z "$(find "$backend/lowcode_api" -name '*.py' ! -path "$backend/lowcode_api/cli.py" -print -quit)" ] || die '客户包不能包含后端业务源码'
    # 核对所有模块的 ELF 架构，避免 AMD64/ARM64 混打。
    for module in app _cli auth settings; do
      set -- "$backend/lowcode_api/$module."*.so
      [ "$#" -eq 1 ] && [ -f "$1" ] || die "后端缺少或重复编译模块：$module"
    done
    find "$backend/lowcode_api" -type f -name '*.so' -exec sh -ec '
      expected=$1; shift
      for file do
        [ "$(od -An -tu1 -N6 "$file" | xargs)" = "127 69 76 70 2 1" ] &&
        [ "$(od -An -tu1 -j18 -N2 "$file" | xargs)" = "$expected" ] || {
          printf "错误的扩展架构：%s\n" "$file" >&2; exit 1;
        }
      done
    ' sh "$machine" {} + || die '后端需求架构与实际产物不一致'
    ;;
  source) backend=$SERVER ;;
  *) die 'LOWCODE_BACKEND_FORMAT 必须为 source 或 so' ;;
esac
[ -f "$backend/docs/openapi.json" ] && [ -f "$backend/requirements.lock" ] || die '后端产物缺少接口文档或依赖锁文件'
cmp -s "$backend/requirements.lock" "$SERVER/requirements.lock" || die '后端产物依赖锁文件不是当前版本'
api_image="lowcode-api-runtime:$version-$arch"
web_image="lowcode-web-runtime:$version-$arch"
base_nginx=${NGINX_IMAGE:-nginx:1.27-alpine}
case "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$base_nginx" 2>/dev/null || true)" in
  "linux/$arch") docker tag "$base_nginx" "$web_image" ;;
  *)
    printf 'FROM %s\n' "$base_nginx" | docker build --provenance=false --platform "linux/$arch" -t "$web_image" -
    ;;
esac
docker build --provenance=false --platform "linux/$arch" --build-arg "PYTHON_IMAGE=${PYTHON_IMAGE:-python:3.12-alpine3.23}" \
  -f "$DIR/Dockerfile.api-runtime" -t "$api_image" "$SERVER"
for image in "$api_image" "$web_image"; do
  [ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = "linux/$arch" ] || die "镜像架构不匹配：$image"
done
mkdir -p -- "$out/frontend/nginx" "$out/frontend/dist" "$out/web_backend" "$out/env" "$out/iso"
# 镜像版本由打包锁定，不交给安装人员选择。
sed -e "s|@API_IMAGE@|$api_image|g" -e "s|@WEB_IMAGE@|$web_image|g" "$DIR/docker-compose.yml" > "$out/docker-compose.yml"
# README 中的解包命令使用实际的归档文件名。
archive=$(basename -- "$out").tar.gz
sed "s|@ARCHIVE@|$archive|g" "$DIR/README.md" > "$out/README.md"
cp "$DIR/load_images.sh" "$out/"
chmod 755 -- "$out/load_images.sh"
cp "$DIR/env/lowcode_backend.env" "$out/env/"
cp "$DIR/frontend/nginx/lowcode.conf" "$DIR/frontend/nginx/lowcode.noauth.conf" "$DIR/frontend/nginx/lowcode.routes.inc" "$out/frontend/nginx/"
# 单机 Nginx 和 CSM 网关共用同一张错误页，客户包不带 CSM 转发配置。
cp "$DIR/csm/lowcode_50x.html" "$out/frontend/nginx/"
cp -R "$dist"/. "$out/frontend/dist/"
# 源码版也只带 API 业务和接口文档，不复制仓库、测试或缓存。
tar -c --exclude=__pycache__ --exclude='*.pyc' -C "$backend" lowcode_api docs/openapi.json requirements.lock | tar -x -C "$out/web_backend"
cp "$DIR/.env.template" "$out/.env"
docker save -o "$out/iso/lowcode-images.tar" "$api_image" "$web_image"
printf '%s\n' "$arch" > "$out/iso/architecture"
printf '%s\n' "$api_image" > "$out/iso/api-image"
printf '%s\n' "$web_image" > "$out/iso/web-image"
(cd "$out/iso" && sha256sum architecture api-image web-image lowcode-images.tar > SHA256SUMS)
# Windows 挂载目录可能全部可写；归档时收紧组和其他用户的写权限。
tar --transform='flags=r;s,^[^/]*,lowcode,' --mode='u+rwX,go+rX,go-w' --owner=0 --group=0 -czf "$out.tar.gz" -C "$(dirname -- "$out")" "$(basename -- "$out")"
(cd "$(dirname -- "$out")" && sha256sum "$(basename -- "$out").tar.gz" > "$(basename -- "$out").tar.gz.sha256")
echo "离线包生成成功：$out.tar.gz ($arch / $kind)"
