# Django 服务独立运行；数据库迁移由部署者显式执行。
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock \
    && useradd --system --uid 10001 --create-home lowcode
COPY --chown=lowcode:lowcode config ./config
COPY --chown=lowcode:lowcode platform_api ./platform_api
COPY --chown=lowcode:lowcode manage.py ./manage.py
USER lowcode
EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "60", "--access-logfile", "-", "--error-logfile", "-"]
