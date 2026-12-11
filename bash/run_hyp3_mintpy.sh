#!/bin/bash

# run MintPy time-series analysis on HYP3 InSAR pairs

# nohup ./run_hyp3_mintpy.sh > run_hyp3_mintpy.log 2>&1 &
#
# start with clean environment
#mamba deactivate


# cd /data/insar/SANEM/SDK/DESCENDING/mintpy84
#cd /data/insar/DIXVA/SDK/DESCENDING/mintpy85
#cd /data/insar/DIXVA/SDK/ASCENDING/mintpy86/
cd /data/insar/SANEM/SDK/DESCENDING/mintpy84big

# generate InSAR pairs with HYP3
#
# run notebook interactively
# code  /home/feigl/FringeFlow/hyp3/hyp3_insar_stack_for_ts_v2.ipynb
# hyp3_insar_stack_for_ts_v2.ipynb

# warp the TIF files
#mamba run -n hyp3 python warp.py > warp.out 2> warp.err

#exclude ['20170712_20200825', '20200801_20211206']

# ValueError: Invalid NaN value found in the following kept pairs for Bperp or coherence!
#         They likely have issues, check them and maybe exclude them in your network.
#         ['20190627_20200117']
# (base) bash-5.1$ mkdir data.BAD
# (base) bash-5.1$ ls data/*20190627_20200117*

# (base) bash-5.1$ ls -d data/*20190627_20200117*
# data/S1_307991_IW1_20190627_20200117_VV_INT40_5782  data/S1_307991_IW1_20190627_20200117_VV_INT40_5782.zip
# (base) bash-5.1$ mv `ls -d data/*20190627_20200117*` data.BAD/
runname=mintpy84big

rm -rf inputs *.h5 pic  coherenceSpatialAvg.txt


# perform time-series analysis with MintPy - average phase velocity only

mamba run -n fringeflow smallbaselineApp.py ${runname}.cfg > ${runname}.out 2> ${runname}.err


# repeat the analysis on same data set for the height_correlation method
cd ..
mkdir -p ${runname}hcorr
cd ${runname}hcorr/
rm -rf inputs *.h5 pic  coherenceSpatialAvg.txt
ln -sf ../${runname}/data .   # link data directory
cat ../${runname}/${runname}.cfg | sed 's/mintpy.troposphericDelay.method = no/mintpy.troposphericDelay.method = height_correlation/' > ${runname}hcorr.cfg
cp ../${runname}/exclude_ifgrams.txt .
mamba run -n fringeflow smallbaselineApp.py ${runname}hcorr.cfg > ${runname}hcorr.out 2> ${runname}hcorr.err

# repeat the analysis on same data set using atmospheric correction from ERA
cd ..
mkdir -p ${runname}era
cd ${runname}era/
rm -rf inputs *.h5 pic  coherenceSpatialAvg.txt
ln -sf ../${runname}/data .
cat ../${runname}/${runname}.cfg | sed 's/mintpy.troposphericDelay.method = no/mintpy.troposphericDelay.method = pyaps/' > ${runname}era.cfg
cp ../${runname}/exclude_ifgrams.txt .
mamba run -n fringeflow smallbaselineApp.py ${runname}era.cfg > ${runname}era.out 2> ${runname}era.err

