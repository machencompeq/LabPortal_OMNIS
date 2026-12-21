# 建置位置是 專案/LOCALLLM（要用到 skills、skills-open 與 models.json）：docker compose build
FROM python:3.12-slim-bookworm
WORKDIR /app/agent
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
COPY agent/requirements.txt .
RUN grep -v pytest requirements.txt > /tmp/r.txt && pip install --no-cache-dir -r /tmp/r.txt
COPY models.json /app/models.json
COPY skills /app/skills
COPY skills-open /app/skills-open
COPY agent /app/agent
USER 1000:1000
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8790/agent/api/health', timeout=4)"
CMD ["python", "-m", "omnis_agent", "serve", "--host", "0.0.0.0"]
