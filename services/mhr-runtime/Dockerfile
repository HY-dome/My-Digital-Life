FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MHR_MODEL_DIR=/models/assets \
    MHR_MAX_VERTEX_COUNT=1000000

WORKDIR /srv/mhr-runtime

# Install CPU-only PyTorch first to avoid CUDA runtime dependencies.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.13.0

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# 在不挂载模型权重的情况下验证 MHR 包及其 PyMomentum 原生依赖可导入。
RUN python -c "from mhr import MHR; print('MHR and PyMomentum runtime imports are ready')"

COPY app.py schemas.py asset_validation.py ./
COPY mhr_runtime ./mhr_runtime
COPY tests ./tests
RUN python -m unittest discover -s tests -p 'test_asset_validation.py' -v && python -m unittest discover -s tests -p 'test_app.py' -v && python -m unittest discover -s tests -p 'test_health.py' -v && python -m unittest discover -s tests -p 'test_schemas.py' -v && python -m unittest discover -s tests -p 'test_skeleton.py' -v && rm -rf tests
RUN useradd --system --uid 10001 --create-home mhr
USER 10001:10001

EXPOSE 8892
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8892"]
