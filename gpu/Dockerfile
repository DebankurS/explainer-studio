ARG CUDA_VERSION=13.2.1
ARG WHISPER_CPP_REF=v1.9.6
ARG WHISPER_CPP_COMMIT=96ec4d9823e9d0211944172da35f9f29134af990

FROM nvidia/cuda:${CUDA_VERSION}-devel-ubuntu24.04 AS whisper
ARG WHISPER_CPP_REF
ARG WHISPER_CPP_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates cmake git \
    && rm -rf /var/lib/apt/lists/*
ARG CUDA=ON
ARG CUDA_ARCHITECTURES=
RUN git clone -q --depth 1 --branch "${WHISPER_CPP_REF}" https://github.com/ggml-org/whisper.cpp /tmp/whisper.cpp \
    && test "$(git -C /tmp/whisper.cpp rev-parse HEAD)" = "${WHISPER_CPP_COMMIT}" \
    && cmake -S /tmp/whisper.cpp -B /tmp/whisper.cpp/build -DGGML_CUDA=${CUDA} -DBUILD_SHARED_LIBS=OFF -DCMAKE_BUILD_TYPE=Release \
        ${CUDA_ARCHITECTURES:+"-DCMAKE_CUDA_ARCHITECTURES=${CUDA_ARCHITECTURES}"} \
    && cmake --build /tmp/whisper.cpp/build -j --config Release --target whisper-cli

FROM nvidia/cuda:${CUDA_VERSION}-runtime-ubuntu24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    UV_NO_CACHE=1 \
    HF_HOME=/cache/huggingface \
    PATH="/opt/vk/venv/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    curl \
    ffmpeg \
    libgomp1 \
    libsndfile1 \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /cache/huggingface && chmod 1777 /cache/huggingface

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /uvx /usr/local/bin/

WORKDIR /opt/vk
COPY pyproject.toml uv.lock /opt/vk/
RUN UV_PROJECT_ENVIRONMENT=/opt/vk/venv uv sync --locked --no-dev \
    && LIB=$(/opt/vk/venv/bin/python -c "from pathlib import Path; import sysconfig; print(Path(sysconfig.get_path('purelib')).parent)") \
    && ln -sfn /workspace/train_data "$LIB/data" \
    && ln -sfn /workspace/ckpts "$LIB/ckpts"

ARG GPU_ENGINES="chatterbox dia orpheus"
COPY engines/ /opt/vk/engines/
RUN for e in $GPU_ENGINES; do \
      UV_PROJECT_ENVIRONMENT="/opt/vk/engines/$e/venv" uv sync --project "/opt/vk/engines/$e" --locked --no-dev; \
    done

COPY --from=whisper /tmp/whisper.cpp/build/bin/whisper-cli /usr/local/bin/whisper-cli

WORKDIR /workspace
