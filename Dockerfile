# =============================================================================
# Stage 1: build. Has git and uv; none of it reaches the final image.
# Keep it the same as the build stage of Dockerfile.landing: Docker then builds it once for both.
# =============================================================================
FROM python:3.13-alpine AS build

RUN apk add --no-cache git
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Python dependencies, in their own virtualenv. Only pyproject.toml is copied first,
# so this layer is rebuilt when the dependencies change, not on each code change.
# The project itself is not installed: the app runs from /app.
RUN python -m venv --without-pip /opt/venv
COPY pyproject.toml /tmp/pyproject.toml
RUN uv pip install --no-cache --python /opt/venv/bin/python -r /tmp/pyproject.toml

# The code. Git history becomes one small JSON file for the landing pages
# (landing/git_metadata.py reads it), then .git is removed.
WORKDIR /app
COPY . .
RUN python scripts/generate_git_metadata.py \
    && rm -rf .git \
    && mkdir -p staticfiles \
    && chmod +x docker-entrypoint*.sh

# =============================================================================
# Stage 2: ship. Runtime libraries, the virtualenv and the code.
# =============================================================================
FROM python:3.13-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:${PATH}" \
    DATABASE_TYPE=sqlite \
    DEBUG=False \
    ALLOWED_HOSTS=*

# bash: the entrypoint script. Cron is the crond of BusyBox, already in the base image.
# gettext: compilemessages at container start; tzdata: time zones for Django
# fonts: OG image generation; Pango and HarfBuzz: report PDFs (WeasyPrint)
RUN apk add --no-cache \
    bash \
    gettext \
    tzdata \
    font-liberation \
    font-dejavu \
    pango \
    harfbuzz \
    harfbuzz-subset

COPY --from=build /opt/venv /opt/venv
COPY --from=build /app /app
COPY --from=build /app/docker-entrypoint.sh /docker-entrypoint.sh
# A second copy outside /app: the entrypoint puts it back when a bind mount hides /app
COPY --from=build /app/landing/git_metadata_cache.json /opt/git_metadata_cache.json

WORKDIR /app
EXPOSE 8000

ENTRYPOINT ["/docker-entrypoint.sh"]
CMD ["sh", "-c", "gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 120 --access-logfile - --error-logfile - --log-level info blik.wsgi:application"]
