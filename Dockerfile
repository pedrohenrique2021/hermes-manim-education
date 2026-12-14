# hermes-manim-education — imagem com tudo o que o Manim precisa (Cairo, Pango, ffmpeg, LaTeX).
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1 \
    HME_OUT=/data/output \
    HME_BASE_URL=http://host.docker.internal:11434

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential pkg-config libcairo2-dev libpango1.0-dev ffmpeg \
        texlive-latex-base texlive-latex-extra texlive-fonts-recommended dvisvgm \
        fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY examples ./examples
RUN pip install .

WORKDIR /data
VOLUME ["/data"]
ENTRYPOINT ["hme"]
CMD ["--help"]
