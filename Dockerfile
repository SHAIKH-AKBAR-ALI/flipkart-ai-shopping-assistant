FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 --create-home app
COPY --chown=app:app backend ./backend
COPY --chown=app:app evals ./evals
COPY --chown=app:app verified-variants.json laptop-seed.json ./
USER app
EXPOSE 8001
CMD ["sh", "-c", "exec uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8001}"]
