# lowcode-allinone 单容器镜像：supervisord + 内置 Nginx + Uvicorn (TCP 127.0.0.1:8000，无 api.sock)
# 本 Dockerfile 面向 build-release.sh 生成的纯净构建上下文（仅含编译后 .so、cli.py shim 与前端 dist/）。
ARG PYTHON_IMAGE=python:3.12-alpine3.23
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LOWCODE_DB_ENGINE=sqlite \
    LOWCODE_DB_NAME=/var/lib/lowcode/lowcode.sqlite3

WORKDIR /app

# 安装 Nginx、supervisord 与 su-exec，创建低权限后端运行用户 lowcode (10001:10001)
RUN apk add --no-cache nginx supervisor su-exec \
    && addgroup -S -g 10001 lowcode \
    && adduser -S -D -u 10001 -G lowcode -h /home/lowcode lowcode \
    && mkdir -p /var/lib/lowcode /etc/lowcode-nginx /etc/nginx/conf.d /etc/supervisor /run/nginx /var/log/nginx \
    && rm -f /etc/nginx/http.d/default.conf /etc/nginx/conf.d/default.conf \
    && chown -R lowcode:lowcode /var/lib/lowcode \
    && chown -R nginx:nginx /run/nginx /var/lib/nginx /var/log/nginx

# 安装锁定版 Python 依赖
COPY backend/requirements.lock /app/requirements.lock
RUN pip install --no-cache-dir --only-binary=:all: -r /app/requirements.lock

# 拷贝已编译后端产物（仅 .so 与 cli.py shim）及 OpenAPI 定义
COPY --chown=lowcode:lowcode backend/lowcode_api /app/lowcode_api
COPY --chown=lowcode:lowcode backend/docs/openapi.json /app/docs/openapi.json

# 拷贝前端静态构建产物
COPY frontend/dist /usr/share/nginx/html

# 拷贝内置 Nginx、supervisord 及入口脚本
COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/lowcode.conf /etc/lowcode-nginx/lowcode.conf
COPY nginx/lowcode.noauth.conf /etc/lowcode-nginx/lowcode.noauth.conf
COPY nginx/lowcode.routes.inc /etc/lowcode-nginx/lowcode.routes.inc
COPY nginx/lowcode_50x.html /etc/lowcode-nginx/lowcode_50x.html
COPY supervisord.conf /etc/supervisor/supervisord.conf
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh

# 构建期纯净性兜底校验：禁止任何业务 .py 源码、数据库文件、密钥文件、node_modules、.git 进入镜像
RUN set -eu; \
    test -f /app/lowcode_api/cli.py; \
    extra_py="$(find /app/lowcode_api -type f -name '*.py' ! -path '/app/lowcode_api/cli.py' -print -quit)"; \
    if [ -n "$extra_py" ]; then echo "禁止包含业务源码: $extra_py" >&2; exit 1; fi; \
    bad_files="$(find /app /usr/share/nginx/html /etc/lowcode-nginx \( -name '*.sqlite3' -o -name '*.sqlite3-*' -o -name '.env' -o -name '.env.*' -o -name '.runtime.env' -o -name '.htpasswd' -o -name 'node_modules' -o -name '.git' \) -print -quit)"; \
    if [ -n "$bad_files" ]; then echo "镜像内存在禁止文件: $bad_files" >&2; exit 1; fi

EXPOSE 80

HEALTHCHECK --interval=5s --timeout=4s --retries=15 \
    CMD wget -q -O /dev/null http://127.0.0.1/health || exit 1

CMD ["/usr/local/bin/entrypoint.sh"]
