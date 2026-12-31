# TASK-001 占位镜像：保证 `docker compose config/build` 的 build context 有效。
# 真实前端镜像（Vite 构建 + Nginx 静态托管）在 TASK-003 中替换本文件。
FROM nginx:1.27-alpine

COPY . /usr/share/nginx/html

EXPOSE 80
