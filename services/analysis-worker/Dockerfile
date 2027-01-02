FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp PYTHONPATH=/opt/worker
WORKDIR /opt/worker
COPY worker.py executor_runner.py ./
RUN groupadd --system --gid 10002 worker && useradd --system --uid 10002 --gid worker --no-create-home worker
USER 10002:10002
ENTRYPOINT ["python", "/opt/worker/worker.py"]
