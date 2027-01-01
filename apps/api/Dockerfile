FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
WORKDIR /app
COPY requirements-runtime-linux-py311.lock .
RUN pip install --no-cache-dir -r requirements-runtime-linux-py311.lock
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini .
# 运行时仅需读取应用和迁移文件；数据库由独立 PostgreSQL 服务管理。
RUN groupadd --system --gid 10001 api && useradd --system --uid 10001 --gid api --no-create-home api && mkdir -p /var/lib/my-digital-life/mhr-trusted-assets /var/lib/my-digital-life/muscle-experimental-data && chown -R 10001:10001 /var/lib/my-digital-life
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
