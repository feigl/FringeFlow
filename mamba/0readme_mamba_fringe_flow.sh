#!/bin/bash

#cd /software/feigl
#cd /scratch/feigl


# create an environment with current versions of ASF, HYP3, and MINTPY
mamba create -n fringeflow -y
mamba activate fringeflow

mamba install -c conda-forge asf_search hyp3_sdk

# install MintPy from source ("editable" mode)
python -m pip install -e /home/feigl/MintPy

mamba install pandas ipympl ipython ipykernel -y




