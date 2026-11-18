#!/usr/bin/env bash
# 从开发产物更新一端；release 只提升 dev 当前已运行的那一端。
set -Eeuo pipefail
cd -- "$(dirname -- "$0")"
. ./files-runtime.sh
side=${1:-}
case "$side" in web|api) ;; *) fail 'Side must be web or api.' ;; esac
load_profile "${2:-}"
lock_publish

# 防止在文件模式尚未启用时，修改旧镜像模式仍在使用的环境。
[ "$(docker inspect -f '{{.Config.Image}}' "$project-web-1")" = nginx:1.27-alpine ] || fail 'Lowcode file mode is not active.'
[ "$(docker inspect -f '{{.Config.Image}}' "$project-lowcode-api-1")" = python:3.12-alpine3.23 ] || fail 'Lowcode file mode is not active.'
old=$(readlink -- "$LOWCODE_FILES_DIR/$side-current")
valid_version() { [[ "$1" =~ ^$side-[A-Za-z0-9][A-Za-z0-9_.-]{0,90}$ ]]; }
valid_version "$old" || fail 'Invalid current release pointer.'
[ -d "$LOWCODE_FILES_DIR/$old" ] || fail 'Current files are missing.'

archive=
if [ "$profile" = release ]; then
  source_dir="$PWD/files/dev"
  version=$(readlink -- "$source_dir/$side-current")
  valid_version "$version" || fail 'Invalid dev release pointer.'
  [ -d "$source_dir/$version" ] || fail 'Dev files are missing.'
  if [ "$side" = api ]; then
    # 确认正在运行的进程目录与当前版本一致，避免提升未重启的代码。
    running=$(docker exec lowcode-dev-lowcode-api-1 readlink /proc/1/cwd)
    [ "$running" = "/run/lowcode-files/$version" ] || fail 'Dev API files do not match the running process.'
  fi
else
  version="$side-${3:-}"
  valid_version "$version" || fail 'Invalid release version.'
  archive="/root/lowcode-$version.tar.gz"
  [ -f "$archive" ] || fail 'Uploaded file archive is missing.'
fi

if [ "$old" = "$version" ]; then
  wait_health
  printf 'Already running %s in %s.\n' "$version" "$profile"
  exit 0
fi

staging=
trap 'if [ -n "$staging" ]; then rm -rf -- "$staging"; fi' EXIT
candidate="$LOWCODE_FILES_DIR/$version"
if [ ! -d "$candidate" ]; then
  staging=$(mktemp -d "$LOWCODE_FILES_DIR/.upload.XXXXXX")
  if [ "$profile" = release ]; then
    cp -a --reflink=auto -- "$source_dir/$version/." "$staging/"
  else
    tar --extract --gzip --file "$archive" --directory "$staging" --no-same-owner --no-same-permissions
  fi
  chmod -R a+rX "$staging"
  chmod 755 "$staging"
  if [ "$side" = web ]; then
    for file in index.html simulator.html materials/manifest.json; do
      [ -s "$staging/$file" ] || fail "Missing dist file: $file."
    done
  else
    for file in lowcode_api/app.py docs/openapi.json requirements.lock; do
      [ -s "$staging/$file" ] || fail "Missing API file: $file."
    done
    if [ "$profile" = dev ]; then conf_api_deps "$staging"; fi
  fi
  mv -T -- "$staging" "$candidate"
  staging=
fi

if [ "$side" = api ]; then api_preflight "$version"; fi
set_current "$side" "$version"
refresh() {
  if [ "$side" = api ]; then
    dc restart lowcode-api </dev/null && dc exec -T web nginx -s reload </dev/null || return 1
  fi
  wait_health
}
if ! refresh; then
  printf 'Update failed. Restoring %s.\n' "$old" >&2
  if set_current "$side" "$old" && refresh; then
    printf 'Previous version restored.\n' >&2
  else
    printf 'Automatic rollback could not be verified.\n' >&2
  fi
  exit 1
fi
if [ -n "$archive" ]; then rm -f -- "$archive"; fi
printf 'Published %s to %s: https://172.30.1.163:%s/lowcode/designer/\n' "$version" "$profile" "$port"
