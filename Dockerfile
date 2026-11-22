# Recipe for the container image: everything the voice agent needs to run, packed into one box (D52).
#   Build:  docker build -t mila .
#   Run:    docker run --rm -p 8080:8080 --env-file .env mila        then open http://localhost:8080
# Cloudflare builds this same file when you run "npx wrangler deploy" in cloudflare/.

# 1. Start from a small Linux that already has Python 3.13 ("slim" = no compilers, no manuals).
FROM python:3.13-slim

# 2. Python settings for containers: print logs at once (no buffering), no .pyc files, quiet pip.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 3. All following paths are inside /app in the container.
WORKDIR /app

# 4. Dependencies first, code second. Every line is a cached "layer": as long as requirements.txt does not
#    change, Docker reuses the slow pip install and only copies the new code (seconds instead of a minute).
COPY requirements.txt .
RUN pip install -r requirements.txt

# 5. Only what the server needs: no tests, scripts, docs or keys (see also .dockerignore).
COPY app ./app
COPY static ./static

# 6. Never run as root: if someone broke in through the app, they could not change the code or the system.
#    The app may only write to /app/data (emergency JSON copies of calls if the database is down).
RUN useradd --create-home --uid 10001 mila && mkdir -p data && chown mila data
USER mila

# 7. The port the server listens on inside the container. Cloudflare's Durable Object connects to it.
EXPOSE 8080

# 8. Start the server.
#    --host 0.0.0.0           accept connections from outside the container (127.0.0.1 = only from inside)
#    --proxy-headers ...      believe X-Forwarded-Proto from Cloudflare, so the app knows visitors use https
#                             (safe: only Cloudflare can reach the container)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips", "*"]
