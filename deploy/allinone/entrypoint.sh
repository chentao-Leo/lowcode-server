#!/bin/sh
# lowcode-allinone 单容器入口：初始化/校验 SQLite -> 选择 Nginx 鉴权配置 -> 启动 supervisord
set -eu

export LOWCODE_DB_ENGINE=${LOWCODE_DB_ENGINE:-sqlite}
export LOWCODE_DB_NAME=${LOWCODE_DB_NAME:-/var/lib/lowcode/lowcode.sqlite3}

# 防止遗失主库或错挂数据目录时隐式新建空库
if [ -L "$LOWCODE_DB_NAME" ] || { [ ! -f "$LOWCODE_DB_NAME" ] && [ -n "$(find /var/lib/lowcode -mindepth 1 -maxdepth 1 -print -quit)" ]; }; then
  echo '数据目录已有文件但没有有效的 lowcode.sqlite3，请先检查原库。' >&2
  exit 1
fi

# 以 lowcode (10001:10001) 执行新库初始化或旧库兼容验收（保留原库数据）
su-exec lowcode:lowcode python -m lowcode_api.cli init

# 根据 LOWCODE_PROJECT_BASE_URL 自动选择单机/对接 Nginx 配置
conf=lowcode.conf
if [ -n "${LOWCODE_PROJECT_BASE_URL:-}" ]; then
  conf=lowcode.noauth.conf
else
  if [ ! -f /etc/nginx/.htpasswd ] || [ ! -s /etc/nginx/.htpasswd ]; then
    echo '单机模式缺少非空 /etc/nginx/.htpasswd，请先执行 ./load_images.sh --local-user <账号>' >&2
    exit 1
  fi
  if ! su-exec nginx:nginx test -r /etc/nginx/.htpasswd; then
    echo '单机模式 /etc/nginx/.htpasswd 不可被 nginx 用户读取，请调整权限为 0644 或重新执行 ./load_images.sh --local-user <账号>' >&2
    exit 1
  fi
fi

cp "/etc/lowcode-nginx/$conf" /etc/nginx/conf.d/default.conf
nginx -t

exec /usr/bin/supervisord -n -c /etc/supervisor/supervisord.conf
