#!/bin/bash
# Build the Lox taskbar menu plugin inside a copy of the base image, against the
# exact Plasma/KF6/Qt versions that image ships. Output goes to /out (DESTDIR).
# If matching -devel packages can't be installed (e.g. the repos moved on while
# the base image is frozen), skip the plugin: Plasma's standard menu stays.
set -euxo pipefail
mkdir -p /out

devel=()
for pair in qt6-qtbase:qt6-qtbase-devel kf6-kcoreaddons:kf6-kcoreaddons-devel \
    kf6-ki18n:kf6-ki18n-devel kf6-kio-core:kf6-kio-devel kf6-kservice:kf6-kservice-devel \
    libplasma:libplasma-devel; do
    runtime=${pair%%:*}
    ver=$(rpm -q --qf '%{VERSION}-%{RELEASE}' "$runtime")
    devel+=("${pair##*:}-${ver}")
done

if ! dnf5 install -y --setopt=install_weak_deps=False cmake gcc-c++ extra-cmake-modules "${devel[@]}"; then
    echo "WARNING: lox-taskbarmenu skipped: no -devel packages matching the base image"
    exit 0
fi

cmake -S /src -B /build -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
cmake --build /build -j"$(nproc)"
DESTDIR=/out cmake --install /build
find /out -type f
