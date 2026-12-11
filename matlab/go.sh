#!/bin/bash

rsync -rav -e "ssh -A -o 'ProxyJump ash.ssec.wisc.edu'" emidio.ssec.wisc.edu:/data/insar/BRADY/SDK/DESCENDING/mintpy63/avgPhaseVelocity.h5 /Volumes/feigl/insar/BRADY/SDK/DESCENDING/mintpy63/avgPhaseVelocity.h5

