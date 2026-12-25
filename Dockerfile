FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN useradd --create-home --uid 1000 airsense

COPY requirements.txt requirements-ml.txt ./
RUN pip install -r requirements.txt

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./

RUN mkdir -p instance && chown airsense:airsense instance

FROM base AS trainer

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install -r requirements-ml.txt

USER airsense
CMD ["python", "-m", "app.ml.train"]

FROM base AS web

USER airsense
EXPOSE 8000

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "150", "app.main:create_app()"]