# 团子账本 · Dango Ledger 后端镜像（构建上下文是仓库根目录）
#   docker build -f deploy/Dockerfile -t dango-ledger-api .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    DANGO_HOST=0.0.0.0 \
    DANGO_PORT=8000 \
    DANGO_DATABASE=/data/dango.db

WORKDIR /app

COPY dango-backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY dango-backend/app ./app
COPY dango-backend/run.py ./run.py
# 运维脚本（清理墓碑数据、备份）也带上，容器里可以直接跑
COPY dango-backend/scripts ./scripts

# 数据库、小票、备份都落在 /data 卷里，容器重建不丢数据
RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"

CMD ["python", "run.py"]
