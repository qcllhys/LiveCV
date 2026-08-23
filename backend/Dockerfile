FROM python:3.11-slim

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
COPY valid_agent ./valid_agent
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" .

RUN groupadd --system --gid 10001 livecv \
    && useradd --system --uid 10001 --gid livecv --create-home livecv \
    && mkdir -p /data \
    && chown -R livecv:livecv /data /app

ENV HOME=/home/livecv
USER livecv

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
