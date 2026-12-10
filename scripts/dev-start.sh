#!/bin/sh
# lowcode-server 本地联调一键启动脚本（Git Bash / Linux / WSL）
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
ENV_FILE=${LOWCODE_ENV_FILE:-"$REPO_ROOT/.env"}
TEMPLATE_FILE="$REPO_ROOT/.env.local.example"

if [ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]; then
  VENV_PYTHON="$REPO_ROOT/.venv/Scripts/python.exe"
elif [ -x "$REPO_ROOT/.venv/bin/python" ]; then
  VENV_PYTHON="$REPO_ROOT/.venv/bin/python"
else
  echo "未找到本地虚拟环境 .venv，请先创建 .venv 并安装 requirements.lock。" >&2
  exit 1
fi

gen_secret() {
  "$VENV_PYTHON" -c "import secrets; print(secrets.token_hex(48))"
}

if [ ! -f "$ENV_FILE" ]; then
  [ -f "$TEMPLATE_FILE" ] || { echo "未找到模板文件：$TEMPLATE_FILE" >&2; exit 1; }
  secret=$(gen_secret)
  awk -v s="$secret" '
    BEGIN { done = 0 }
    { sub(/\r$/, "") }
    /^[[:space:]]*LOWCODE_SECRET_KEY=/ { print "LOWCODE_SECRET_KEY=" s; done = 1; next }
    { print }
    END { if (!done) print "LOWCODE_SECRET_KEY=" s }
  ' "$TEMPLATE_FILE" > "$ENV_FILE"
  chmod 600 "$ENV_FILE" 2>/dev/null || true
  echo "[lowcode-dev] 已从 .env.local.example 初始化 .env 并生成随机 LOWCODE_SECRET_KEY。"
fi

# 兼容已有 CRLF 行尾的 .env，避免 source 时变量尾部混入 \r
tmp_lf="$ENV_FILE.lf.$$"
tr -d '\r' < "$ENV_FILE" > "$tmp_lf"
if ! cmp -s "$ENV_FILE" "$tmp_lf"; then
  mv "$tmp_lf" "$ENV_FILE"
  chmod 600 "$ENV_FILE" 2>/dev/null || true
  echo "[lowcode-dev] 检测到 .env 含 CRLF，已转换为 LF 行尾。"
else
  rm -f "$tmp_lf"
fi

set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

if [ -z "${LOWCODE_SECRET_KEY:-}" ] || [ "${#LOWCODE_SECRET_KEY}" -lt 32 ]; then
  secret=$(gen_secret)
  tmp_file="$ENV_FILE.tmp.$$"
  awk -v s="$secret" '
    BEGIN { done = 0 }
    { sub(/\r$/, "") }
    /^[[:space:]]*LOWCODE_SECRET_KEY=/ { print "LOWCODE_SECRET_KEY=" s; done = 1; next }
    { print }
    END { if (!done) print "LOWCODE_SECRET_KEY=" s }
  ' "$ENV_FILE" > "$tmp_file"
  mv "$tmp_file" "$ENV_FILE"
  chmod 600 "$ENV_FILE" 2>/dev/null || true
  export LOWCODE_SECRET_KEY="$secret"
  echo "[lowcode-dev] 已自动补全 .env 中的 LOWCODE_SECRET_KEY。"
fi

export LOWCODE_DB_ENGINE=${LOWCODE_DB_ENGINE:-sqlite}
export LOWCODE_DB_NAME=${LOWCODE_DB_NAME:-.data/lowcode.sqlite3}
HOST=${LOWCODE_HOST:-127.0.0.1}
PORT=${LOWCODE_PORT:-8000}

cd "$REPO_ROOT"
echo "[lowcode-dev] 校验数据库与接入配置 (python -m lowcode_api.cli check)..."
"$VENV_PYTHON" -m lowcode_api.cli check

if [ "${1:-}" = "--check-only" ]; then
  echo "[lowcode-dev] --check-only 完成，未启动服务。"
  exit 0
fi

echo "[lowcode-dev] 启动 lowcode-server: http://$HOST:$PORT (DB=$LOWCODE_DB_NAME, PROJECT_BASE=${LOWCODE_PROJECT_BASE_URL:-<standalone>})"
exec "$VENV_PYTHON" -m uvicorn lowcode_api.app:app --host "$HOST" --port "$PORT" --workers 1 --no-proxy-headers
