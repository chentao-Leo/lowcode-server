#!/bin/sh
# 只管理当前低代码实例；接入参数统一读取 auth.json。
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
action=${1:-start}
if [ "$action" = update ]; then
  update_target=${2:-all}
  profile=${3:-default}
else
  update_target=all
  profile=${2:-default}
fi
case "$profile" in default|dev|test|release) ;; *) echo '环境只能为 default、dev、test 或 release。' >&2; exit 2;; esac
suffix=""
[ "$profile" = default ] || suffix=".$profile"
ENV_FILE="$DIR/.env$suffix"
AUTH_FILE="$DIR/auth$suffix.json"

die() { echo "$*" >&2; exit 1; }
# .env 按模板使用 KEY=value；读取时不 source，避免配置内容被当成 shell 执行。
env_value() { sed -n "s/^$1=//p" "$ENV_FILE"; }
need_docker() {
  command -v docker >/dev/null || die '请安装 Docker Engine。'
  if docker compose version >/dev/null 2>&1; then
    compose_kind=plugin
  elif command -v docker-compose >/dev/null && docker-compose version >/dev/null 2>&1; then
    compose_kind=standalone
  else
    die '未找到 Docker Compose（支持 docker compose 或 docker-compose，需支持 --wait）。'
  fi
  docker info >/dev/null 2>&1 || die 'Docker 未运行，或当前用户没有访问 Docker 的权限。'
}
compose() {
  if [ "$compose_kind" = plugin ]; then docker compose "$@"; else docker-compose "$@"; fi
}
need_config() {
  [ -f "$ENV_FILE" ] && [ -f "$AUTH_FILE" ] && [ -f "$DIR/lowcode-config.js" ] ||
    die "配置尚未生成，请先编辑 $AUTH_FILE，再执行 sh start.sh $profile。"
  project=$(env_value LOWCODE_PROJECT_NAME)
  case "$project" in ''|*[!a-z0-9_-]*) die 'LOWCODE_PROJECT_NAME 只能包含小写字母、数字、连字符、下划线。';; esac
  case "$project" in [a-z0-9]*) ;; *) die 'LOWCODE_PROJECT_NAME 必须以字母或数字开头。';; esac
  data_dir=$(env_value LOWCODE_SQLITE_DIR)
  case "$data_dir" in /*) ;; *) die 'LOWCODE_SQLITE_DIR 必须是专用的 Linux 绝对路径。';; esac
  case "$data_dir" in /|/srv|/var|/home|/tmp|*/../*|*/..|*/./*|*'/replace/with/'*|*'
'*) die '请填写低代码专用数据目录，不能使用根目录、上级目录或占位值。';; esac
  [ ! -L "$data_dir" ] || die 'SQLite 目录不能是符号链接。'
  secret=$(env_value LOWCODE_SECRET_KEY)
  [ "${#secret}" -ge 32 ] && [ "$secret" != REPLACE_WITH_RANDOM_SECRET ] || die '服务密钥未生成；请先初始化配置。'
  host_network=$(env_value LOWCODE_HOST_NETWORK)
}
dc() {
  if [ -n "$host_network" ]; then
    compose --project-name "$project" --env-file "$ENV_FILE" -f "$DIR/compose.yaml" -f "$DIR/compose.host-network.yaml" "$@"
  else
    compose --project-name "$project" --env-file "$ENV_FILE" -f "$DIR/compose.yaml" "$@"
  fi
}
lock() {
  # 初始化前就加锁，防止并行首次启动生成两份不同密钥。
  lock_dir="$DIR/.lock-$profile"
  mkdir "$lock_dir" 2>/dev/null || die "当前实例已有操作进行中：$lock_dir。"
  trap 'rmdir "$lock_dir"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' HUP TERM
}
load_images() {
  requested=${1:-all}
  case "$requested" in all|api|web) ;; *) die '更新目标只能是 all、api 或 web。';; esac
  image_source=$(env_value LOWCODE_IMAGE_SOURCE)
  [ -n "$image_source" ] || image_source=offline
  if [ "$image_source" = registry ] || [ "$image_source" = local ]; then
    api_image=$(env_value LOWCODE_API_IMAGE)
    web_image=$(env_value LOWCODE_WEB_IMAGE)
    [ -n "$api_image" ] && [ -n "$web_image" ] || die '内部镜像模式必须填写前后端镜像地址。'
    if [ "$image_source" = registry ]; then
      case "$requested" in
        all) docker pull "$api_image" "$web_image" ;;
        api) docker pull "$api_image" ;;
        web) docker pull "$web_image" ;;
      esac
    fi
    case "$requested" in
      all) docker image inspect "$api_image" "$web_image" >/dev/null 2>&1 || die '前后端镜像不可用；registry 模式请检查拉取，local 模式请先 docker load。' ;;
      api) docker image inspect "$api_image" >/dev/null 2>&1 || die 'API 镜像不可用；local 模式请先 docker load。' ;;
      web) docker image inspect "$web_image" >/dev/null 2>&1 || die '前端镜像不可用；local 模式请先 docker load。' ;;
    esac
    return
  fi
  [ "$image_source" = offline ] || die 'LOWCODE_IMAGE_SOURCE 只能是 offline、registry 或 local。'
  # 镜像版本属于发行包，不能被旧 .env 留在上一版；此时尚不要求已初始化。
  api_image=$(sed -n 's/^LOWCODE_API_IMAGE=//p' "$DIR/.env.example")
  web_image=$(sed -n 's/^LOWCODE_WEB_IMAGE=//p' "$DIR/.env.example")
  [ -n "$api_image" ] && [ -n "$web_image" ] || die '未配置前后端镜像版本。'
  # 本机已有同名镜像也要校验，避免旧版本或缺失清单绕过发行包核对。
  [ "$requested" = all ] || die '客户离线包只支持整体启动，不能按单个服务更新。'
  [ -f "$DIR/SHA256SUMS" ] && [ -f "$DIR/images.lock" ] ||
    die '发行包缺少 SHA256SUMS 或 images.lock；请使用完整离线部署包。'
  (cd "$DIR" && sha256sum -c SHA256SUMS) || die '离线包完整性校验失败。'
  if ! docker image inspect "$api_image" "$web_image" >/dev/null 2>&1; then
    [ -f "$DIR/images.tar" ] || die '缺少镜像且未找到 images.tar；请使用完整离线交付包。'
    docker load --input "$DIR/images.tar"
  fi
  docker image inspect "$api_image" "$web_image" >/dev/null 2>&1 || die '导入后仍未找到配置指定的镜像，请检查发行包版本。'
  if [ -f "$DIR/images.lock" ]; then
    for image_name in "$api_image" "$web_image"; do
      # 新旧 Docker 可能分别返回 OCI index ID 或镜像 config ID，两者均由构建包明确记录。
      # 仍支持旧版两列清单；重复、格式错误和未知镜像不能绕过校验。
      expected_ids=$(awk -v name="$image_name" '
        function digest(value) { return value ~ /^sha256:[0-9a-f]+$/ && length(value) == 71 }
        $1 == name {
          if ((NF != 2 && NF != 3) || !digest($2) || (NF == 3 && !digest($3))) invalid = 1
          count++; engine = $2; config = $3
        }
        END { if (invalid || count != 1) exit 2; print engine "|" config }
      ' "$DIR/images.lock") || die '镜像版本与发行包清单不一致，或清单格式无效。'
      expected_id=${expected_ids%%|*}
      config_id=${expected_ids#*|}
      actual_id=$(docker image inspect --format '{{.Id}}' "$image_name")
      if [ "$actual_id" != "$expected_id" ] &&
          { [ -z "$config_id" ] || [ "$actual_id" != "$config_id" ]; }; then
        die "镜像 $image_name 内容与发行包不一致，请校验包后重新 docker load。"
      fi
    done
  fi
}
prepare_config() {
  [ -f "$DIR/configure.py" ] || die '发行包缺少 configure.py，请使用完整部署包。'
  # 使用包内 Python；不需要客户安装 Python，也不执行配置中的任何 shell 内容。
  docker run --rm --network none --workdir /app --env PYTHONPATH=/app --user "$(id -u):$(id -g)" \
    -v "$DIR:/delivery" "$api_image" python /delivery/configure.py /delivery "$profile" "$@"
}
prepare_data() {
  # 拦截本脚本管理的不同环境共用同一 SQLite 目录。
  for config in "$DIR/.env" "$DIR/.env.dev" "$DIR/.env.test" "$DIR/.env.release"; do
    [ -f "$config" ] && [ "$config" != "$ENV_FILE" ] || continue
    other_project=$(sed -n 's/^LOWCODE_PROJECT_NAME=//p' "$config")
    [ "$other_project" != "$project" ] || die '同一部署目录中的不同环境不能使用相同 Compose 项目名。'
    other_dir=$(sed -n 's/^LOWCODE_SQLITE_DIR=//p' "$config")
    [ "$other_dir" != "$data_dir" ] || die '开发、测试和其他实例不能共用 SQLite 目录。'
  done
  if [ ! -d "$data_dir" ]; then
    mkdir -p -- "$data_dir"
    # 只修改本次新建的专用目录，不递归改已有数据的属主和权限。
    chown 10001:10001 "$data_dir" || die '请由有权限的部署用户创建专用数据目录，属主为 10001:10001。'
    chmod 700 "$data_dir"
  fi
  resolved_dir=$(readlink -f "$data_dir")
  [ "$resolved_dir" = "$data_dir" ] || die '数据目录包含符号链接或不规范路径，请填写解析后的绝对路径。'
  if [ ! -f "$data_dir/lowcode.sqlite3" ]; then
    [ -z "$(find "$data_dir" -mindepth 1 -maxdepth 1 -print -quit)" ] ||
      die '数据目录非空且没有 lowcode.sqlite3，禁止隐式创建空库。'
  fi
  # 旧容器可能没有新版标签，逐个检查运行容器的数据挂载，避免迁移时同库双写。
  for candidate in $(docker ps -q); do
    candidate_mount=$(docker inspect --format '{{if .Config.Labels}}{{index .Config.Labels "com.docker.compose.project"}}{{end}}|{{range .Mounts}}{{if eq .Destination "/app/.data"}}{{.Source}}{{end}}{{end}}' "$candidate" 2>/dev/null) || continue
    owner_project=${candidate_mount%%|*}
    source_dir=${candidate_mount#*|}
    if [ "$owner_project" = "$project" ] && [ -n "$source_dir" ] && [ "$source_dir" != "$data_dir" ]; then
      die '已有同名低代码实例正在使用另一数据库目录；请保留原数据路径，未停止原服务。'
    fi
    if [ "$source_dir" = "$data_dir" ] && [ "$owner_project" != "$project" ]; then
      die 'SQLite 目录仍被其他运行容器使用，请先核对并停止对应旧低代码实例，未自动停止任何服务。'
    fi
  done
}
case "$action" in
  init)
    need_docker
    lock
    load_images
    prepare_config --prepare-only
    echo "请编辑 $AUTH_FILE 的实际系统地址；配置后执行 sh start.sh $profile。"
    ;;
  start)
    need_docker
    lock
    load_images
    prepare_config
    need_config
    prepare_data
    [ -z "$host_network" ] || docker network inspect "$host_network" >/dev/null 2>&1 || die '现有系统 Docker 网络不存在，未创建或修改现有系统网络。'
    dc config --quiet
    # 先验证配置及默认安全配置下的真实线程能力，避免旧 Docker/内核不兼容时停掉原服务。
    dc run --rm --no-deps init python -c '
import threading
from lowcode_api.settings import load_settings
load_settings()
worker = threading.Thread(target=lambda: None)
worker.start()
worker.join(timeout=5)
if worker.is_alive():
    raise RuntimeError("低代码运行环境线程检查未完成，请核对镜像与 Docker/内核兼容性")
print("低代码配置和线程预检通过")
'
    # 在停止旧服务之前验数据库与 namespace；失败时保留当前运行服务。
    dc run --rm --no-deps init python -m lowcode_api.cli preflight
    dc stop web lowcode-api
    # 移除已结束的一次性任务，保证本次只初始化一次；数据全在 bind 目录，不删除卷。
    dc rm --force init
    # init 自带持久备份和副本结构验收，再按依赖启动 API/web。
    dc up -d --wait --wait-timeout 120
    echo "低代码 $project 已启动；入口端口 $(env_value LOWCODE_WEB_PORT)，数据目录 $data_dir。"
    ;;
  update)
    # 内部镜像仓库模式只更新指定服务；客户离线包仍使用 start 整体升级。
    image_source=$(env_value LOWCODE_IMAGE_SOURCE)
    [ "$image_source" = registry ] || [ "$image_source" = local ] || die '单服务更新只适用于 LOWCODE_IMAGE_SOURCE=registry 或 local。'
    case "$update_target" in
      all)
        exec sh "$DIR/manage.sh" start "$profile"
        ;;
      web)
        need_docker
        need_config
        lock
        load_images web
        dc config --quiet
        dc up -d --no-deps --wait web
        echo "低代码 $project 的前端已更新；入口端口 $(env_value LOWCODE_WEB_PORT)。"
        ;;
      api)
        need_docker
        need_config
        lock
        load_images api
        dc config --quiet
        # 先做只读预检，再停止旧 API；数据库初始化使用新镜像执行。
        dc run --rm --no-deps init python -m lowcode_api.cli preflight
        dc stop lowcode-api
        dc rm --force init
        dc run --rm --no-deps init python -m lowcode_api.cli init
        dc up -d --no-deps --wait lowcode-api
        echo "低代码 $project 的 API 已更新；数据目录 $(env_value LOWCODE_SQLITE_DIR)。"
        ;;
    esac
    ;;
  status) need_docker; need_config; dc ps -a ;;
  check) need_docker; need_config; dc run --rm --no-deps init python -m lowcode_api.cli check ;;
  logs) need_docker; need_config; dc logs --tail 100 lowcode-api web ;;
  stop) need_docker; need_config; lock; dc stop ;;
  backup)
    need_docker
    need_config
    lock
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    dc exec -T lowcode-api python -m lowcode_api.cli backup --output "/app/.data/backups/lowcode-$stamp.sqlite3"
    echo "SQLite 一致性备份已保存：$data_dir/backups/lowcode-$stamp.sqlite3"
    ;;
  *) echo '用法：sh manage.sh init|start|status|check|logs|stop|backup [default|dev|test|release]；内部仓库更新：sh manage.sh update web|api|all [default|dev|test|release]' >&2; exit 2 ;;
esac
