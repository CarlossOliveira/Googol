# Image of the Googol backend: the four processes (gateway, downloader, barrel, client) share it, each one picks its
# entry point with the container command (see deployment/docker/docker-compose.yaml). Build context: this folder.
# Stage 1: generate the gRPC code (googol_pb2*.py are git-ignored). Needs grpcio-tools, which the image does not keep.
FROM python:3.14-slim AS generate
WORKDIR /app
COPY requirements.txt requirements.dev.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt -r requirements.dev.txt
COPY src ./src
RUN PYTHON=python sh src/stubs/proto/generate.sh

# Stage 2: the image that runs, with only requirements.txt.
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

# googol.properties is not in the image: the compose file mounts it at /app/resources/googol.properties.
COPY --from=generate /app/src ./src

ENTRYPOINT ["python"]
