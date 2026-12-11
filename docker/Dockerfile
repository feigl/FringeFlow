# Use Ubuntu 22.04 as the stable base
FROM ubuntu:22.04

# Prevent interactive prompts during installation
ENV DEBIAN_FRONTEND=noninteractive

# 1. Install system-level dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    cmake \
    git \
    python3 \
    libopenmpi-dev \
    openmpi-bin \
    libhdf5-openmpi-dev \
    libblas-dev \
    liblapack-dev \
    wget \
    curl \
    ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# 2. Force Git to use HTTPS instead of SSH (Fixes the 'publickey' error for submodules)
RUN git config --global url."https://github.com/".insteadOf git@github.com:

# 3. Clone GEOSX source code
# This command creates the folder /opt/GEOSX/
WORKDIR /opt
RUN git clone --recursive https://github.com/GEOSX/GEOSX.git

# 4. Configure and Build
# We move into the exact folder created by Git
WORKDIR /opt/GEOSX
RUN mkdir build && cd build && \
    cmake .. \
    -DENABLE_OPENMPI=ON \
    -DENABLE_HDF5=ON \
    -DCMAKE_BUILD_TYPE=Release && \
    make -j$(nproc)

# 5. Set Environment variables so 'geosx' is in the PATH
ENV PATH="/opt/GEOSX/build/bin:${PATH}"

# Default command when the container starts
ENTRYPOINT ["geosx"]


