# FastAPI 独立镜像；初始化任务和 API 使用同一份代码及依赖。
ARG PYTHON_IMAGE=python:3.12-alpine3.23
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.lock \
    && addgroup -S -g 10001 lowcode \
    && adduser -S -D -u 10001 -G lowcode -h /home/lowcode lowcode
COPY --chown=lowcode:lowcode lowcode_api ./lowcode_api
COPY --chown=lowcode:lowcode docs/openapi.json ./docs/openapi.json
USER lowcode
EXPOSE 8000
CMD ["uvicorn", "lowcode_api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers"]
