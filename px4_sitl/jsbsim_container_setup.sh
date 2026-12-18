#!/bin/bash
# JSBSim C++ kutuphanesini px4io/px4-dev:v1.18.0 icine kurar (kaynaktan, sabit surum).
# Gerekce: sitl_targets_jsbsim.cmake:8-17 FGFDMExec.h bulamazsa tum jsbsim hedef
# bloklerini atlar (kozum kaniti: "unknown target jsbsim_f16u", 2026-12-18).
# Surum: pip jsbsim 1.3.3 ile ayni tag -> Fizik tarafindan tek kaynak (Tutarlilik).
set -euo pipefail
echo "== JSBSim kurulum betigi basladi =="
if [ -f /usr/local/include/JSBSim/FGFDMExec.h ] && ls /usr/local/lib/libJSBSim.so* >/dev/null 2>&1; then
  echo "JSBSIM_ALREADY_OK"
  exit 0
fi
# jsbsim_bridge bagimliliklari (CMakeLists.txt: boost/eigen/tinyxml) - kuruluysa no-op:
apt-get update -qq
apt-get install -y -qq libboost-system-dev libboost-thread-dev libboost-timer-dev \
  libeigen3-dev libtinyxml-dev >/dev/null
cd /tmp
rm -rf jsbsim-src
git clone --depth 1 --branch v1.3.3 https://github.com/JSBSim-Team/jsbsim.git jsbsim-src \
  || git clone --depth 1 https://github.com/JSBSim-Team/jsbsim.git jsbsim-src
cd jsbsim-src
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local \
  -DBUILD_SHARED_LIBS=ON -DBUILD_PYTHON_MODULE=OFF
cmake --build build -j 4
cmake --install build
ldconfig
test -f /usr/local/include/JSBSim/FGFDMExec.h
ls /usr/local/lib/libJSBSim.so* >/dev/null
echo "JSBSIM_INSTALL_OK v1.3.3"
