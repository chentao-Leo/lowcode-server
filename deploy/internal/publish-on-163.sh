#!/usr/bin/env bash
# 由 publish.ps1 经 SSH 传入 target、profile、version；使用现有的运行配置。
set -eu
cd /srv/lowcode-csm-internal
case "$target" in
  web) key=LOWCODE_WEB_IMAGE; service=web ;;
  api) key=LOWCODE_API_IMAGE; service=lowcode-api ;;
  *) exit 2 ;;
esac
case "$profile" in
  dev) port=38201 ;;
  release) port=38202 ;;
  *) exit 2 ;;
esac
config=".env.$profile"
container="lowcode-$profile-$service-1"
value() { sed -n "s/^$key=//p" "$1"; }
running_image() { docker inspect --format '{{if .State.Running}}{{.Config.Image}}{{end}}' "$1"; }
valid_image() { [[ "$1" =~ ^lowcode-$target:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]]; }
fail() { printf '%s\n' "$*" >&2; exit 1; }

# 防止重复粘贴时，两次发布交叉修改同一份配置。
lock=".publish-$profile"
mkdir -- "$lock" || fail "A publish is already in progress for $profile."
trap 'rmdir -- "$lock"' EXIT
[ ! -e ".lock-$profile" ] || fail "manage.sh is already running for $profile."

old_image=$(value "$config")
valid_image "$old_image" || fail "Invalid or duplicate $key in $config."
[ "$(running_image "$container")" = "$old_image" ] || fail "The running $service does not match $config. Check it before publishing."
if [ "$profile" = release ]; then
  new_image=$(value .env.dev)
  valid_image "$new_image" || fail "Invalid or duplicate $key in .env.dev."
  [ "$(running_image "lowcode-dev-$service-1")" = "$new_image" ] || fail "The development container does not match .env.dev."
else
  new_image="lowcode-$target:$version"
  valid_image "$new_image" || fail 'Invalid image tag.'
  transfer="/root/lowcode-$target-$version.tar"
  docker load -i "$transfer" </dev/null
fi
docker image inspect "$new_image" >/dev/null

check() {
  [ "$(running_image "$container")" = "$1" ] || return 1
  curl -kfSs --retry 3 --retry-delay 1 --max-time 10 -o /dev/null \
    "https://172.30.1.163:$port/lowcode-api/health"
}
update() {
  sh manage.sh update "$target" "$profile" </dev/null || return 1
  if [ "$target" = api ]; then
    docker exec "lowcode-$profile-web-1" nginx -s reload </dev/null || return 1
  fi
  check "$1"
}

if [ "$old_image" = "$new_image" ]; then
  check "$new_image"
  printf 'Already running %s in %s.\n' "$new_image" "$profile"
  exit 0
fi

# 切换前保留原配置；只修改 web 或 api 对应的镜像版本。
backup=$(mktemp ".env.$profile.before-publish.XXXXXX")
next=$(mktemp ".env.$profile.next.XXXXXX")
cp -p -- "$config" "$backup"
sed "s|^$key=.*|$key=$new_image|" "$backup" > "$next"
chmod --reference="$backup" "$next"
mv -T -- "$next" "$config"
if ! update "$new_image"; then
  printf 'Update failed. Restoring %s.\n' "$old_image" >&2
  if mv -T -- "$backup" "$config" && (check "$old_image" || update "$old_image"); then
    printf 'Previous version restored.\n' >&2
  else
    printf 'Automatic rollback could not be verified. Please check %s.\n' "$config" >&2
  fi
  exit 1
fi
rm -f -- "$backup"
if [ "$profile" = dev ]; then rm -f -- "$transfer"; fi
printf 'Published %s to %s: https://172.30.1.163:%s/lowcode/designer/\n' "$new_image" "$profile" "$port"
