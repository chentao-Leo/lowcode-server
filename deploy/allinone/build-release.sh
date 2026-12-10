#!/bin/sh
# lowcode-allinone 单容器纯净发版导出脚本（仅在构建机执行，客户无需执行）。
# 整合：前端 dist/ + build.py 编译目标架构 .so + 构建单容器镜像 + docker save + SHA256SUMS + 纯净性强制校验。
set -eu

DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SERVER=$(CDPATH= cd -- "$DIR/../.." && pwd)

die() { echo "ERROR: $*" >&2; exit 1; }

check_only=0
if [ "${1:-}" = "--check-only" ]; then
  check_only=1
  shift
fi

[ "$#" -eq 2 ] || die '用法：sh build-release.sh [--check-only] VERSION amd64|arm64'
version=$1
arch=$2

case "$version" in
  ''|*[!a-zA-Z0-9_.-]*|[.-]*)
    die '版本必须由字母、数字、点、连字符和下划线组成，并以字母或数字开头'
    ;;
esac

case "$arch" in
  amd64)
    machine='62 0'
    build_target='normal'
    ;;
  arm64)
    machine='183 0'
    build_target='arm'
    ;;
  *)
    die '架构仅支持 amd64 或 arm64'
    ;;
esac

out=${LOWCODE_BUNDLE_OUTPUT:-"$SERVER/build/allinone-releases/lowcode-allinone-$version-$arch"}
dist=${LOWCODE_FRONTEND_DIST:-"$SERVER/../lowcode/dist"}
python_image=${PYTHON_IMAGE:-python:3.12-alpine3.23}
allinone_image="lowcode-allinone:$version-$arch"

if [ "$check_only" -eq 0 ]; then
  for p in "$out" "$out.tar.gz" "$out.tar.gz.sha256"; do
    [ ! -e "$p" ] && [ ! -L "$p" ] || die "输出已存在，不会覆盖：$p"
  done
fi

# 1. 校验前端 dist/ 完整性与纯净性
[ -d "$dist" ] || die "未找到前端构建产物目录：$dist（请先在前端仓库执行 npm run build 或设置 LOWCODE_FRONTEND_DIST）"
for file in index.html simulator.html materials/manifest.json; do
  [ -s "$dist/$file" ] || die "前端产物不完整，缺少：$file"
done

# 通用纯净性校验：禁止 .sqlite3 / node_modules / .git / .env 密钥 / 非白名单 .py
verify_no_forbidden_artifacts() {
  target_dir=$1
  allow_cli_shim=$2

  bad=$(find "$target_dir" \( \
      -name '*.sqlite3' -o -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.sqlite3-journal' -o -name '*.db' \
      -o -name 'node_modules' -o -name '.git' \
      -o -name '.runtime.env' -o -name '.htpasswd' -o -name '.env.local' \
      -o -name '__pycache__' -o -name '*.pyc' -o -name '*.pyo' \
    \) -print -quit)
  [ -z "$bad" ] || die "纯净性校验失败，检测到禁止产物：$bad"

  if [ "$allow_cli_shim" = "allow-cli-shim" ]; then
    extra_py=$(find "$target_dir" -type f -name '*.py' ! -path "$target_dir/backend/lowcode_api/cli.py" -print -quit)
    [ -z "$extra_py" ] || die "纯净性校验失败，检测到后端业务源码或多余 .py：$extra_py"
    shim="$target_dir/backend/lowcode_api/cli.py"
    [ -f "$shim" ] || die "纯净性校验失败，缺少 cli.py shim：$shim"
    grep -q 'from \._cli import main' "$shim" || die "cli.py 内容不是预期的 shim 包装"
    # 构建上下文严禁出现任何 .env* 文件
    env_file=$(find "$target_dir" -type f \( -name '.env' -o -name '.env.*' -o -name '*.env' \) -print -quit)
    [ -z "$env_file" ] || die "纯净性校验失败，构建上下文禁止包含环境文件：$env_file"
  else
    any_py=$(find "$target_dir" -type f -name '*.py' -print -quit)
    [ -z "$any_py" ] || die "纯净性校验失败，导出包目录不应包含任何 .py 文件：$any_py"
  fi

  # 扫描所有非二进制配置文本文件，禁止出现非空 LOWCODE_SECRET_KEY 或私钥片段
  secret_hit=$(find "$target_dir" -type f ! -name '*.tar' ! -name '*.tar.gz' ! -name '*.so' ! -name '*.png' ! -name '*.jpg' ! -name '*.webp' ! -name '*.woff2' -exec grep -El '^[[:space:]]*LOWCODE_SECRET_KEY[[:space:]]*=[[:space:]]*[^[:space:]#]+' {} + 2>/dev/null | head -n 1 || true)
  [ -z "$secret_hit" ] || die "纯净性校验失败，检测到非空 LOWCODE_SECRET_KEY 密钥：$secret_hit"
}

verify_backend_so() {
  so_dir=$1
  [ -d "$so_dir/lowcode_api" ] || die "后端编译产物目录无效：$so_dir"
  [ -f "$so_dir/lowcode_api/cli.py" ] && [ ! -e "$so_dir/lowcode_api/app.py" ] || die '后端必须为已编译 .so 产物目录（仅含 cli.py shim，不含 app.py）'
  extra_py=$(find "$so_dir/lowcode_api" -type f -name '*.py' ! -path "$so_dir/lowcode_api/cli.py" -print -quit)
  [ -z "$extra_py" ] || die "纯净性校验失败，后端产物包含业务 .py 源码：$extra_py"

  for module in app _cli auth business database errors models openapi presentation schema settings validation __init__; do
    set -- "$so_dir/lowcode_api/$module."*.so
    [ "$#" -eq 1 ] && [ -f "$1" ] || die "后端缺少或重复编译模块：$module"
  done

  find "$so_dir/lowcode_api" -type f -name '*.so' -exec sh -ec '
    expected=$1; shift
    for file do
      [ "$(od -An -tu1 -N6 "$file" | xargs)" = "127 69 76 70 2 1" ] &&
      [ "$(od -An -tu1 -j18 -N2 "$file" | xargs)" = "$expected" ] || {
        printf "错误的扩展架构：%s\n" "$file" >&2; exit 1;
      }
    done
  ' sh "$machine" {} + || die "后端 .so ELF 架构与目标架构 $arch 不一致"

  [ -f "$so_dir/docs/openapi.json" ] && [ -f "$so_dir/requirements.lock" ] || die '后端产物缺少 docs/openapi.json 或 requirements.lock'
  cmp -s "$so_dir/requirements.lock" "$SERVER/requirements.lock" || die '后端产物 requirements.lock 与当前仓库版本不一致'
}

tmp_root=$(mktemp -d "${TMPDIR:-/tmp}/lowcode-allinone-build.XXXXXX")
win_so_tmp=""
cleanup() {
  rm -rf "$tmp_root"
  [ -z "$win_so_tmp" ] || rm -rf "$win_so_tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

# 2. 获取或通过 build.py 编译目标架构 .so
if [ -n "${LOWCODE_SO_DIR:-}" ]; then
  backend=$LOWCODE_SO_DIR
else
  if [ "$check_only" -eq 1 ]; then
    die '--check-only 模式下请设置 LOWCODE_SO_DIR 指向目标架构已编译 .so 目录，以跳过 build.py Docker 编译'
  fi
  so_build_root="$tmp_root/so-build"
  if [ -n "${LOWCODE_PYTHON:-}" ]; then
    "$LOWCODE_PYTHON" "$SERVER/build.py" "$build_target" --output "$so_build_root" --python-image "$python_image"
  elif command -v python3 >/dev/null 2>&1; then
    python3 "$SERVER/build.py" "$build_target" --output "$so_build_root" --python-image "$python_image"
  elif command -v python >/dev/null 2>&1; then
    python "$SERVER/build.py" "$build_target" --output "$so_build_root" --python-image "$python_image"
  elif command -v py.exe >/dev/null 2>&1; then
    # WSL 调用 Windows py.exe 时，输出目录需位于宿主机盘符路径下，避免 UNC 路径影响 docker buildx
    mkdir -p "$SERVER/build"
    win_so_tmp=$(mktemp -d "$SERVER/build/.allinone-so.XXXXXX")
    so_build_root="$win_so_tmp"
    win_out=$(wslpath -w "$so_build_root")
    win_build=$(wslpath -w "$SERVER/build.py")
    py.exe -3 "$win_build" "$build_target" --output "$win_out" --python-image "$python_image"
  else
    die '未找到 Python 执行 build.py；请安装 python3，或预先运行 build.py 后设置 LOWCODE_SO_DIR'
  fi
  backend="$so_build_root/linux-$arch"
fi

verify_backend_so "$backend"

# 3. 准备纯净 Docker 构建上下文
stage="$tmp_root/context"
mkdir -p "$stage/backend" "$stage/frontend/dist" "$stage/nginx"

tar -c --exclude=__pycache__ --exclude='*.pyc' --exclude='*.pyo' \
  -C "$backend" lowcode_api docs/openapi.json requirements.lock | tar -x -C "$stage/backend"
cp -R "$dist"/. "$stage/frontend/dist/"
cp "$DIR/Dockerfile" "$DIR/supervisord.conf" "$DIR/entrypoint.sh" "$stage/"
cp "$DIR/nginx/nginx.conf" "$DIR/nginx/lowcode.conf" "$DIR/nginx/lowcode.noauth.conf" \
   "$DIR/nginx/lowcode.routes.inc" "$DIR/nginx/lowcode_50x.html" "$stage/nginx/"

# 禁止构建上下文携带任何 api.sock 引用
if grep -q 'api\.sock' "$stage/nginx/lowcode.routes.inc" "$stage/supervisord.conf"; then
  die '配置校验失败：allinone 方案禁止使用 api.sock'
fi

# 构建上下文纯净性强制校验
verify_no_forbidden_artifacts "$stage" "allow-cli-shim"

if [ "$check_only" -eq 1 ]; then
  echo "静态与纯净性校验通过（--check-only，未执行 Docker 构建）：version=$version arch=$arch"
  exit 0
fi

# 4. 构建 lowcode-allinone 单容器镜像
command -v docker >/dev/null 2>&1 || die '未找到 docker 命令，无法构建镜像'
echo "正在构建单容器镜像：$allinone_image (linux/$arch) ..."
docker build --provenance=false --platform "linux/$arch" \
  --build-arg "PYTHON_IMAGE=$python_image" \
  -f "$stage/Dockerfile" -t "$allinone_image" "$stage"

actual_platform=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$allinone_image")
[ "$actual_platform" = "linux/$arch" ] || die "镜像架构不匹配：期望 linux/$arch，实际 $actual_platform"

# 5. 容器内产物纯净性与模块导入验证（宿主机同架构时必跑）
host_arch=$(docker version --format '{{.Server.Arch}}' 2>/dev/null || true)
if [ "$host_arch" = "$arch" ]; then
  echo "正在验证容器内纯净性与 Nginx/Python 扩展加载..."
  docker run --rm --network none --entrypoint "" "$allinone_image" sh -ec '
    test -f /app/lowcode_api/cli.py
    test -z "$(find /app/lowcode_api -type f -name "*.py" ! -path "/app/lowcode_api/cli.py" -print -quit)"
    test -z "$(find /app /usr/share/nginx/html \( -name "*.sqlite3" -o -name "*.sqlite3-*" -o -name ".env" -o -name ".runtime.env" -o -name "node_modules" -o -name ".git" \) -print -quit)"
    python -c "import lowcode_api.app, lowcode_api._cli, lowcode_api.settings, lowcode_api.auth"
    cp /etc/lowcode-nginx/lowcode.noauth.conf /etc/nginx/conf.d/default.conf && nginx -t
    touch /etc/nginx/.htpasswd && cp /etc/lowcode-nginx/lowcode.conf /etc/nginx/conf.d/default.conf && nginx -t
  '
fi

# 6. 导出离线单容器交付包并生成 SHA256SUMS
mkdir -p -- "$out/env" "$out/iso"
sed "s|@ALLINONE_IMAGE@|$allinone_image|g" "$DIR/docker-compose.yml" > "$out/docker-compose.yml"
archive=$(basename -- "$out").tar.gz
sed "s|@ARCHIVE@|$archive|g" "$DIR/README.md" > "$out/README.md"
cp "$DIR/load_images.sh" "$out/"
chmod 755 -- "$out/load_images.sh"
cp "$DIR/env/lowcode_backend.env" "$out/env/"
cp "$DIR/.env.template" "$out/.env"

docker save -o "$out/iso/lowcode-allinone.tar" "$allinone_image"
printf '%s\n' "$arch" > "$out/iso/architecture"
printf '%s\n' "$allinone_image" > "$out/iso/image"
(cd "$out/iso" && sha256sum architecture image lowcode-allinone.tar > SHA256SUMS)

# 7. 对最终导出目录再次执行纯净性强制校验
verify_no_forbidden_artifacts "$out" "no-py"

# 归档并生成整体 SHA256
tar --transform='flags=r;s,^[^/]*,lowcode-allinone,' --mode='u+rwX,go+rX,go-w' --owner=0 --group=0 \
  -czf "$out.tar.gz" -C "$(dirname -- "$out")" "$(basename -- "$out")"
(cd "$(dirname -- "$out")" && sha256sum "$(basename -- "$out").tar.gz" > "$(basename -- "$out").tar.gz.sha256")

echo "纯净单容器离线包生成成功：$out.tar.gz ($arch)"
