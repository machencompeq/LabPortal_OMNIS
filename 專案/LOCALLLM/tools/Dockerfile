# 網站對話的唯讀工具服務（搜尋、讀網頁）。只用標準函式庫，沒有第三方套件。
FROM python:3.12-slim-bookworm
RUN useradd -u 1000 -m tools
USER tools
WORKDIR /app
COPY server.py .
ENV TOOLS_HOST=0.0.0.0 TOOLS_PORT=8791
EXPOSE 8791
CMD ["python", "server.py"]
