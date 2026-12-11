#!/bin/bash



# https://nbviewer.org/github/ASFHyP3/hyp3-docs/blob/main/docs/tutorials/hyp3_insar_stack_for_ts_analysis.ipynb

#mamba create -n mintpykf mintpy pandas jupyter ipympl ipykernel -y

# get standard version
#mamba install mintpy -y

cd $HOME

git clone https://github.com/insarlab/MintPy.git
git clone https://github.com/insarlab/PyAPS.gi

mamba create -n mintpykf  -y
mamba activate mintpykf

# overwrite with local version
cd $HOME/MintPy
git pull
mamba install mintpy -y --file $HOME/MintPy/requirements.txt
which smallbaselineApp.py

# add PyAPS
cd $HOME/PyAPS
git pull
mamba install pyaps3 -y --file $HOME/PyAPS/requirements.txt --file $HOME/PyAPS/tests/requirements.txt

# 2025/06/10 above fails

# install standard version with:
mamba create -n mintpy -c conda-forge mintpy -y

#Now the pyaps routines work fine. Indeed, the GRB files now download smoothly.
And the results are properly geocoded in UTM.
And the results using pyaps look better than the ones from height_correlation.
I attribute the previous errors to my clumsy attempts at setting up environments to run using a juypter notebook. Thanks again!

 # 20260203 install standard version with:
mamba create -n mintpy163 -c conda-forge mintpy=1.6.3 ipykernel -y

## 20260204 install development version
git clone https://github.com/insarlab/MintPy.git
cd MintPy

mamba create -n mintpy_dev python=3.10 -c conda-forge -y

# 2. Activate the environment
mamba activate mintpy_dev

# 3. Install dependencies from requirements.txt
# We use mamba to install the heavy hitters first to ensure optimized binaries
mamba install --file requirements.txt -c conda-forge -y

# 4. Install MintPy in editable/development mode
# This installs any remaining dependencies and links the source code
pip install -e .

python -c "import mintpy; print(f'Source: {mintpy.__file__}')"

B. Update pyproject.toml (Optional but Recommended)
If you want to be able to run prep_hyp3.py from any directory just by typing the name (like you do with smallbaselineApp.py), you should add it to the entry points in the pyproject.toml file located in the MintPy root directory.

Open MintPy/pyproject.toml.

Find the [project.scripts] section.

Add this line:

Ini, TOML
prep_hyp3 = "mintpy.prep.prep_hyp3:main"
Update your editable install:

Bash
pip install -e .

mamba activate mintpy_dev


pip install --editable .

sdiff -s ./src/mintpy/cli/prep_hyp3_ORIG.py ./src/mintpy/cli/prep_hyp3.py
sdiff -s ./src/mintpy/prep_hyp3_ORIG.py ./src/mintpy/prep_hyp3.py


mkdir -p src/mintpy/prep
touch src/mintpy/prep/__init__.py

mv mintpy/prep_hyp3.py mintpy/prep/

mamba install gdal -c conda-forge

# 20260208 install modeling utilities
cd $HOME
git clone https://github.com/geodesymiami/SourceInversion.git
cd SourceInversion
export SOURCEINVERSION_HOME=${PWD}

git clone https://github.com/EliTras/VSM.git ${SOURCEINVERSION_HOME}/src/VSM
touch ${SOURCEINVERSION_HOME}/src/VSM/__init__.py

#pip install -e .

mamba install -c conda-forge --file ${SOURCEINVERSION_HOME}/src/VSM/VSM/requirements.txt

export PATH=${SOURCEINVERSION_HOME}/src/cli:$PATH
export PYTHONPATH=${SOURCEINVERSION_HOME}/src:${SOURCEINVERSION_HOME}/src/VSM/VSM:$PYTHONPATH

#mamba  install pyrocko

# # 2. Install the C-libraries pyrocko needs
# mamba install -c conda-forge gsl fftw pyqt

# # 3. Force a fresh install of pyrocko
# pip uninstall pyrocko -y
# pip install pyrocko

cd /Users/feigl/

# 1. Clone the standalone kite repository
git clone https://github.com/pyrocko/kite.git

# 2. Install it in editable mode
cd kite
pip install -e .