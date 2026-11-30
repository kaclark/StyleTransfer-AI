FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install --no-cache-dir "Pillow>=11,<13" \
    && useradd --system --uid 10001 --home-dir /app studio \
    && mkdir -p /app/models /app/data \
    && chown -R studio:studio /app

COPY --chown=studio:studio *.py *.js *.html *.css *.sql /app/
COPY --chown=studio:studio manifest.webmanifest /app/
COPY --chown=studio:studio icons/ /app/icons/

USER studio

EXPOSE 8000

CMD ["python", "serve.py", "--host", "0.0.0.0", "--port", "8000", "--multiuser"]
