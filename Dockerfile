FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates ffmpeg blender fonts-dejavu-core \
    python3 python3-venv python3-flask python3-requests python3-cryptography python3-numpy python3-pil \
 && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv --system-site-packages /venv && /venv/bin/pip install --no-cache-dir piper-tts
WORKDIR /app
COPY app app
COPY blender blender
RUN useradd -m autotube && mkdir -p data models && chown autotube data
USER autotube
ENV PATH=/venv/bin:$PATH HOST=0.0.0.0 DATA_DIR=/app/data
EXPOSE 8000
CMD ["python3", "-m", "app"]
