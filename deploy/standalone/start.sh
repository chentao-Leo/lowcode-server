#!/bin/sh
# 编辑同目录 auth.json 后执行；自动导入镜像、生成内部配置并启动全部低代码服务。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec sh "$DIR/manage.sh" start "${1:-default}"
