# Image of the Googol backend: the four processes (gateway, downloader, barrel, client) share it, each one picks its
# entry point with the container command (see deployment/docker/docker-compose.yaml). Build context: this folder.
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

# googol.properties is not in the image: the compose file mounts it at /app/resources/googol.properties.
COPY src ./src

# The gRPC code is generated, not versioned (googol_pb2*.py are git-ignored).
RUN PYTHON=python sh src/stubs/proto/generate.sh

ENTRYPOINT ["python"]
