#!/bin/sh
# 独立低代码部署入口；只管理本配置对应的服务，不操作其他项目。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ENV_FILE="$DIR/.env"
CONFIG_FILE="$DIR/lowcode-config.js"

dc() { docker compose --env-file "$ENV_FILE" -f "$DIR/compose.yaml" "$@"; }
need_config() {
  [ -f "$ENV_FILE" ] && [ -f "$CONFIG_FILE" ] || { echo '请先执行 init 并填写配置。' >&2; exit 1; }
}
env_value() { sed -n "s/^$1=//p" "$ENV_FILE"; }

case "${1:-}" in
  init)
    [ ! -e "$ENV_FILE" ] && [ ! -e "$CONFIG_FILE" ] || { echo '配置已存在，未覆盖。' >&2; exit 1; }
    command -v openssl >/dev/null || { echo '需要 OpenSSL 来生成服务密钥。' >&2; exit 1; }
    umask 077
    secret=$(openssl rand -hex 48)
    sed "s/REPLACE_WITH_RANDOM_SECRET/$secret/" "$DIR/.env.example" > "$ENV_FILE"
    cp "$DIR/lowcode-config.example.js" "$CONFIG_FILE"
    chmod 600 "$ENV_FILE"
    chmod 644 "$CONFIG_FILE"
    echo '配置已创建：请填写 .env 的证书路径，并在 lowcode-config.js 中填写项目来源。'
    ;;
  start)
    need_config
    if grep -q '^LOWCODE_SECRET_KEY=REPLACE_WITH_RANDOM_SECRET$' "$ENV_FILE"; then
      echo '服务密钥尚未生成，请检查初始化配置。' >&2
      exit 1
    fi
    cert=$(env_value LOWCODE_TLS_CERT); key=$(env_value LOWCODE_TLS_KEY); data_dir=$(env_value LOWCODE_SQLITE_DIR)
    case "$cert:$key:$data_dir" in *'/replace/with/'*|*REPLACE_WITH_RANDOM_SECRET*) echo '请先填写有效的证书及数据目录。' >&2; exit 1;; esac
    for path in "$cert" "$key" "$data_dir"; do
      case "$path" in /*) ;; *) echo '证书和数据目录必须填写 Linux 绝对路径。' >&2; exit 1;; esac
    done
    [ -f "$cert" ] && [ -f "$key" ] || { echo '未找到证书或私钥文件。' >&2; exit 1; }
    [ ! -L "$data_dir" ] || { echo 'SQLite 目录不能是符号链接。' >&2; exit 1; }
    if [ ! -d "$data_dir" ]; then
      mkdir -p -- "$data_dir"
      # 只修改本次创建的专用目录，绝不递归修改已有目录。
      chown 10001:10001 "$data_dir"
      chmod 700 "$data_dir"
    fi
    dc config --quiet
    if [ ! -e "$data_dir/lowcode.sqlite3" ]; then
      [ -z "$(find "$data_dir" -mindepth 1 -maxdepth 1 -print -quit)" ] || { echo '数据目录非空且没有预期数据库，请先检查。' >&2; exit 1; }
      echo '初始化新的 SQLite 数据库。'
      dc run --rm --no-deps lowcode-api python manage.py migrate
    fi
    dc up -d
    echo '服务已启动；请用配置的 HTTPS 地址访问 /health 检查数据库。'
    ;;
  project)
    need_config
    slug=${2:-}; project_name=${3:-$slug}
    case "$slug" in ''|*[!A-Za-z0-9_-]*) echo '项目标识只能使用字母、数字、下划线或连字符。' >&2; exit 1;; esac
    [ "${#slug}" -le 64 ] || { echo '项目标识最多 64 个字符。' >&2; exit 1; }
    mkdir -p "$DIR/secrets"
    chmod 700 "$DIR/secrets"
    credential_file="$DIR/secrets/$slug.txt"
    [ ! -e "$credential_file" ] || { echo '凭据文件已存在，未覆盖或轮换。' >&2; exit 1; }
    umask 077
    set -C
    if ! dc exec -T lowcode-api python manage.py create_integration "$slug" --name "$project_name" > "$credential_file"; then
      # 输出中断时项目可能已经创建；保留文件，避免误删唯一可恢复的凭据。
      echo "创建未完成，请检查服务和项目状态；输出文件保留在 $credential_file，未自动轮换密钥。" >&2
      exit 1
    fi
    echo "项目凭据已写入：$credential_file；请仅通过安全渠道交给项目后端。"
    ;;
  status) need_config; dc ps ;;
  *) echo '用法：sh manage.sh init | start | status | project 项目标识 [项目名称]' >&2; exit 2 ;;
esac
