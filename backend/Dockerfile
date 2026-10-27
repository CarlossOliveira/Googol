# One image for every Googol process (gateway, barrel, downloader, client); docker-compose.yml picks the command.
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src src
COPY googol.properties .
# The gRPC code is not in git: generate it here (same pinned grpcio-tools as requirements.txt).
RUN python -m grpc_tools.protoc -Isrc --python_out=src --grpc_python_out=src src/stubs/proto/googol.proto

ENV PYTHONPATH=/app/src
