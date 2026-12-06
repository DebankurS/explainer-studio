ARG CUDA_IMAGE=nvidia/cuda:12.6.3-base-ubuntu24.04
FROM ${CUDA_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/vk/venv/bin:/root/.local/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    ffmpeg \
    git \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

WORKDIR /opt/vk
COPY gpu/pyproject.toml gpu/uv.lock /opt/vk/
RUN UV_PROJECT_ENVIRONMENT=/opt/vk/venv uv sync --locked --no-dev \
    && LIB=$(/opt/vk/venv/bin/python -c "from pathlib import Path; import sysconfig; print(Path(sysconfig.get_path('purelib')).parent)") \
    && ln -sfn /workspace/train_data "$LIB/data" \
    && ln -sfn /workspace/ckpts "$LIB/ckpts"

ARG GPU_ENGINES="chatterbox dia orpheus"
COPY gpu/engines/ /opt/vk/engines/
RUN for e in $GPU_ENGINES; do \
      UV_PROJECT_ENVIRONMENT="/opt/vk/engines/$e/venv" uv sync --project "/opt/vk/engines/$e" --locked --no-dev; \
    done

RUN git clone -q --depth 1 https://github.com/ggml-org/whisper.cpp /tmp/whisper.cpp \
    && cmake -S /tmp/whisper.cpp -B /tmp/whisper.cpp/build -DBUILD_SHARED_LIBS=OFF -DCMAKE_BUILD_TYPE=Release \
    && cmake --build /tmp/whisper.cpp/build -j --config Release --target whisper-cli \
    && cp /tmp/whisper.cpp/build/bin/whisper-cli /usr/local/bin/whisper-cli \
    && rm -rf /tmp/whisper.cpp

WORKDIR /workspace
