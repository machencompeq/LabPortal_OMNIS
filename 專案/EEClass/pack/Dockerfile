# 固定 Debian 12：與 eeclass 待辦 App 相同理由，playwright 1.49 的字型在 Debian 13 裝不起來。
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Taipei PACK_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && python -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*
# crawler/：部署時從 115_1_curriculum 複製進來（不含 .env、cookie.txt、手動提醒.json）
COPY crawler ./crawler
COPY server ./server
COPY web ./web
VOLUME ["/data"]
EXPOSE 8000
CMD ["uvicorn", "server.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
