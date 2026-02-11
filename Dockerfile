FROM ubuntu:24.04

LABEL maintainer="geotiff-to-zim"
LABEL description="Converts GeoTIFF files into ZIM map files for Kiwix"

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

# Install GDAL, Python, zim-tools, and dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    python3-gdal \
    gdal-bin \
    zim-tools \
    curl \
    ca-certificates \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Create data directories
RUN mkdir -p /data/input /data/output /tmp/work

# Copy conversion script
COPY scripts/convert.py /opt/convert.py
RUN chmod +x /opt/convert.py

# Default environment variables
ENV INPUT_DIR=/data/input
ENV OUTPUT_DIR=/data/output
ENV ZIM_NAME=geotiff-maps
ENV ZIM_TITLE="GeoTIFF Maps"
ENV ZIM_DESCRIPTION="Offline map generated from GeoTIFF files"
ENV ZIM_CREATOR="geotiff-to-zim"
ENV ZIM_PUBLISHER="Self-hosted"
ENV ZIM_LANGUAGE=eng
ENV MIN_ZOOM=0
ENV MAX_ZOOM=18
ENV TILE_FORMAT=png
ENV NUM_PROCESSES=0
ENV GDAL_MEMORY=2

VOLUME ["/data/input", "/data/output"]

ENTRYPOINT ["python3", "/opt/convert.py"]
