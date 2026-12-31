# TASK-001 占位镜像：保证 `docker compose config/build` 的 build context 有效。
# 真实 API 镜像（Python 3.12 + FastAPI + uvicorn）在 TASK-002 中替换本文件。
FROM python:3.12-slim

WORKDIR /app

COPY . .

EXPOSE 8000

CMD ["python", "-m", "http.server", "8000"]
