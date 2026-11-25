#!/usr/bin/env bash
# 内部脚本共用 Compose 参数、环境检查和健康检查。
load_profile() {
  profile=$1
  case "$profile" in
    dev|release) ;;
    *) fail 'Environment must be dev or release.' ;;
  esac
  project="lowcode-$profile"
  export LOWCODE_FILES_DIR="$PWD/files/$profile"
  [ -f ".env.$profile" ] || fail "Missing .env.$profile."
  [ "$(sed -n 's/^LOWCODE_PROJECT_NAME=//p' ".env.$profile")" = "$project" ] || fail 'Unexpected project name.'
}

fail() { printf '%s\n' "$*" >&2; exit 1; }
compose() {
  if docker compose version >/dev/null 2>&1; then docker compose "$@"; else docker-compose "$@"; fi
}
compose_for() {
  local file=$1
  shift
  compose --project-name "$project" --project-directory "$PWD" --env-file ".env.$profile" -f "$file" "$@"
}
dc() { compose_for compose.files.yaml "$@"; }
lock_publish() {
  exec 9>.files-publish.lock
  flock -n 9 || fail 'A lowcode file publish is already in progress.'
  [ ! -e ".publish-$profile" ] && [ ! -e ".lock-$profile" ] || fail 'A legacy lowcode deployment is already in progress.'
}
set_current() {
  # 在同一目录内原子替换指针，Nginx 不会读到上传了一半的 dist。
  local side=$1 version=$2 next="$LOWCODE_FILES_DIR/.$1-current-$$"
  ln -s -- "$version" "$next" && mv -Tf -- "$next" "$LOWCODE_FILES_DIR/$side-current"
}
health() {
  # 文件模式没有宿主机低代码端口；通过容器内部健康接口确认服务，入口由 CSM 网关负责。
  docker exec "$project-web-1" wget -q -O /dev/null http://127.0.0.1/health || return 1
  docker exec "$project-lowcode-api-1" python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=3)' || return 1
}
wait_health() {
  local n
  for ((n=0; n<15; n++)); do
    if health; then return 0; fi
    sleep 2
  done
  return 1
}
api_preflight() {
  local candidate="/run/lowcode-files/$1"
  dc run --rm -T --no-deps --workdir "$candidate" -e "PYTHONPATH=$candidate/.deps" \
    lowcode-api python -m lowcode_api.cli preflight </dev/null
}
conf_api_deps() {
  local candidate=$1 hash target staging
  hash=$(sha256sum "$candidate/requirements.lock")
  hash=${hash%% *}
  target="$PWD/python-deps/$hash"
  if [ ! -d "$target" ]; then
    # 依赖没变时直接复用；变了先装到新目录，失败时正在运行的环境不受影响。
    staging=$(mktemp -d "$PWD/python-deps/.install.XXXXXX")
    if docker run --rm -v "$candidate/requirements.lock:/tmp/requirements.lock:ro" \
      -v "$staging:/deps" python:3.12-alpine3.23 python -m pip install \
      --disable-pip-version-check --no-cache-dir --only-binary=:all: --target /deps -r /tmp/requirements.lock </dev/null; then
      chmod 755 "$staging"
      mv -T -- "$staging" "$target"
    else
      printf 'Installing Python dependencies failed. Current files are unchanged.\n' >&2
      rm -rf -- "$staging"
      return 1
    fi
  fi
  ln -s -- "/opt/lowcode-deps/$hash" "$candidate/.deps"
}
