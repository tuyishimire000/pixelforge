# Build ego-qc + egorec_reader inside Docker (same ffmpeg as runtime)
FROM rust:1.85-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential pkg-config libssl-dev libzstd-dev libclang-dev patchelf \
    python3-dev python3-pip \
    libavformat-dev libavcodec-dev libavutil-dev libavfilter-dev libavdevice-dev libswscale-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY ego-recorder/rust /build
RUN cargo build -p ego-qc --release && cp target/release/ego-qc /ego-qc
RUN pip install --break-system-packages maturin \
    && cd egorec_reader && maturin build --release --out /wheels --skip-auditwheel --manylinux=off

# Pin to Bookworm so ffmpeg libs match
FROM python:3.11-slim-bookworm AS base
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg libgl1 libglib2.0-0 libpulse0 wget \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# MediaPipe Tasks HandLandmarker model (required for hand detection in intervals stage)
RUN wget -q -O /app/hand_landmarker.task \
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"

COPY processing/cpu/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY --from=builder /ego-qc /usr/local/bin/ego-qc
RUN chmod +x /usr/local/bin/ego-qc
COPY --from=builder /wheels/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/egorec_reader*.whl && rm /tmp/*.whl

COPY processing/cpu/common.py processing/cpu/handler.py /app/
COPY processing/cpu/stages/ /app/stages/

CMD ["python", "-u", "handler.py"]
