# OMNIS 整合後台：只讀狀態＋管理者登入。非 root（uid 10001）、可在唯讀根檔案系統執行，資料在 /data。
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMNIS_ADMIN_DATA_DIR=/data \
    OMNIS_ADMIN_PREFIX=/admin
WORKDIR /srv/omnis-admin
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY omnis_admin/ omnis_admin/
RUN useradd -r -u 10001 -M -s /usr/sbin/nologin omnis \
 && mkdir -p /data /config /notes \
 && chown 10001:10001 /data
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:8000'+os.environ.get('OMNIS_ADMIN_PREFIX','/admin').rstrip('/')+'/healthz',timeout=3)"
# 不用 uvicorn 的 proxy headers：來源 IP 由程式依 OMNIS_ADMIN_TRUST_PROXY 自己取（只信最右邊的 X-Forwarded-For）
# 單一 worker：登入限流在記憶體，多 worker 會各算各的
CMD ["uvicorn", "omnis_admin.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--no-proxy-headers", "--no-server-header", "--no-access-log"]
