# HaMeR GPU RunPod image — ego hand-tracking on .egorec
# Build from teleop-manager root: ./scripts/build-processing-gpu.sh

# Stage 1: egorec_reader wheel
FROM rust:1.85-slim-bookworm AS egorec
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential pkg-config libssl-dev libzstd-dev libclang-dev python3-dev python3-pip \
    libavformat-dev libavcodec-dev libavutil-dev libavfilter-dev libavdevice-dev libswscale-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY ego-recorder/rust /build
RUN pip install --break-system-packages maturin \
    && cd egorec_reader && maturin build --release --out /wheels --skip-auditwheel --manylinux=off

# Stage 2: Runtime
FROM pytorch/pytorch:2.3.0-cuda11.8-cudnn8-runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential git ffmpeg libgl1-mesa-glx libglib2.0-0 libsm6 libxext6 libxrender-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# HaMeR dependencies
RUN pip install --no-cache-dir "numpy<2" \
    && pip install --no-cache-dir 'git+https://github.com/facebookresearch/detectron2.git' --no-build-isolation \
    && pip install --no-cache-dir 'git+https://github.com/mattloper/chumpy' --no-build-isolation \
    && pip install --no-cache-dir xtcocotools --no-build-isolation

# hamer-pipeline (includes hamer/, models/)
COPY hamer-pipeline /tmp/hamer-pipeline

# HaMeR package first
RUN pip install --no-cache-dir -e /tmp/hamer-pipeline/hamer --no-deps \
    && pip install --no-cache-dir "numpy<2" gdown "opencv-python<4.10" pyrender pytorch-lightning scikit-image \
    smplx==0.1.28 yacs mmcv==1.3.9 timm einops pandas

# ViTPose
RUN pip install -e /tmp/hamer-pipeline/hamer/third-party/ViTPose 2>/dev/null || pip install timm

# MANO model
RUN mkdir -p /tmp/hamer-pipeline/hamer/_DATA/data/mano \
    && cp /tmp/hamer-pipeline/models/MANO_RIGHT.pkl /tmp/hamer-pipeline/hamer/_DATA/data/mano/

# egorec_reader
COPY --from=egorec /wheels/*.whl /tmp/
RUN pip install --no-cache-dir /tmp/egorec_reader*.whl && rm -f /tmp/egorec_reader*.whl

# hamer-pipeline (run_pipeline, hamer_engine, etc.)
RUN pip install --no-cache-dir /tmp/hamer-pipeline

# RunPod handler
COPY processing/gpu/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY processing/gpu/common.py processing/gpu/handler.py /app/
COPY processing/gpu/stages/ /app/stages/

ENV PYTHONUNBUFFERED=1
CMD ["python", "-u", "handler.py"]
