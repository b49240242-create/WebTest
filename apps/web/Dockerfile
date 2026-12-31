# WebTest Web 镜像（真实版，TASK-003）：Node 构建静态资源 + Nginx 托管并反代 /api
FROM node:22-alpine AS build

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:1.27-alpine

# 仅拷贝 nginx 配置与构建产物；严禁 COPY 整个构建上下文（会把源码与配置文件暴露到静态根目录）
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
