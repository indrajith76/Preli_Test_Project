FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p instance

ENV PORT=8000
EXPOSE 8000

CMD ["sh", "-c", "gunicorn --workers 1 --threads 32 --timeout 30 --bind 0.0.0.0:${PORT:-8000} wsgi:app"]
