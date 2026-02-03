
# Create the environment with ISCE2 and core dependencies
mamba create -n isce2_burst -c conda-forge \
    python=3.9 \
    isce2 \
    gdal \
    git \
    h5py \
    numpy \
    fftw \
    scipy \
    scons \
    opencv \
    pip

# Activate the environment
mamba activate isce2_burst
# Install Snaphu for phase unwrapping
mamba install -c conda-forge snaphu

# Optional: Install the HyP3 plugin to use their exact wrappers
pip install git+https://github.com/ASFHyP3/hyp3-isce2.git