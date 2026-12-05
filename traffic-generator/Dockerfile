FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN pip install --upgrade pip==26.3 \
    && pip install -r requirements-dev.txt

RUN useradd --create-home --uid 10002 --shell /usr/sbin/nologin genuser

COPY --chown=genuser:genuser pyproject.toml ./
COPY --chown=genuser:genuser generator ./generator
COPY --chown=genuser:genuser tests ./tests

USER genuser

EXPOSE 9105

CMD ["python", "-m", "generator.cli"]
