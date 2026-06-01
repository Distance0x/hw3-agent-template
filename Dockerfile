# ============================================================================
# homework3 - Multi-Stage Dockerfile
# ============================================================================

# ==================== Stage 1: Build React Frontend ====================
FROM node:18-alpine AS frontend-builder

WORKDIR /frontend

# 复制 package.json 并安装依赖
COPY agent-frontend/package.json ./
RUN npm install --registry=https://registry.npmmirror.com

# 复制前端源代码
COPY agent-frontend ./

# 构建生产版本
RUN npm run build

# ==================== Stage 2: Python Runtime ====================
FROM python:3.11-slim

# 设置工作目录
WORKDIR /app

# 安装系统依赖：
# - curl 用于健康检查
# - 中文字体、antiword、libmagic1 用于内置文档工具
# - external_skill_runtime.py 会直接执行 .py/.js/.sh，运行时需要 python、node、bash
RUN apt-get update && apt-get install -y \
    bash \
    curl \
    nodejs \
    npm \
    antiword \
    libmagic1 \
    fonts-wqy-microhei \
    fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

# 复制依赖文件
COPY requirements.txt .

# 安装 Python 依赖
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 复制应用代码
COPY main.py .
COPY config.py .
COPY .env .
COPY models/ ./models/
COPY engine/ ./engine/
COPY builtin_tools/ ./builtin_tools/
COPY utils/ ./utils/
COPY skills/ ./skills/

# 从 frontend-builder 复制构建好的前端资源
COPY --from=frontend-builder /frontend/build /app/frontend

# 创建工作空间目录
RUN mkdir -p /app/workspaces

# 暴露端口
EXPOSE 5000

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:5000/health || exit 1

# 环境变量
ENV PYTHONUNBUFFERED=1
ENV SERVICE_PORT=5000

# 启动命令
CMD ["python", "main.py"]
