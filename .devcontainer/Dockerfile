FROM mcr.microsoft.com/devcontainers/python:3.10

WORKDIR /workspaces/rapa_json_sampler

# 시스템 패키지 보강 (데이터 분석/다운로드 시 자주 필요한 도구)
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        git \
        unzip \
        libssl-dev \
        libffi-dev \
        libpq-dev && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

COPY requirements-devcontainer.txt requirements-devcontainer.txt

RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements-devcontainer.txt

