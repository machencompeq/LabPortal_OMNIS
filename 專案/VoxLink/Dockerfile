# VoxLink API：只有 Web/API/DB，不含 ASR 模型（模型跑 GPU 主機）
FROM python:3.12-slim
WORKDIR /srv/voxlink
COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt
COPY voxlink/ voxlink/
COPY index.html voxlink-live.js library.html ./
RUN useradd -r -u 10001 voxlink && mkdir -p /data && chown voxlink /data
USER voxlink
ENV VOXLINK_DATA_DIR=/data
EXPOSE 8000
CMD ["uvicorn", "voxlink.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
