#!/bin/sh
# 在线一致性备份仅针对当前低代码实例，不读取现有系统数据库。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sh "$DIR/manage.sh" backup "${1:-default}"
