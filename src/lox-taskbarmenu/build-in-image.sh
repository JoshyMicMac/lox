#!/bin/bash
# Build the Lox taskbar menu plugin inside a copy of the base image, against the
# exact Plasma/KF6/Qt versions that image ships. Output goes to /out (DESTDIR).
# If matching -devel packages can't be installed (e.g. the repos moved on while
# the base image is frozen), skip the plugin: Plasma's standard menu stays.
set -euxo pipefail
mkdir -p /out

# The base image may be older than Fedora's repos (it is frozen), so every KDE Frameworks and Qt
# -devel package is pinned to the exact version installed in the image. Otherwise dnf pulls in a
# newer dependency (e.g. KF6Package 6.33 next to KF6CoreAddons 6.32) and CMake refuses the mix.
devel=()
while read -r name ver; do
    devel+=("${name}-devel-${ver}")
done < <(rpm -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\n' 'kf6-*' 'qt6-*' libplasma | grep -v -- '-devel ' | sort -u)
# kf6-kio's runtime package is kf6-kio-core, but the -devel package is kf6-kio-devel
ver=$(rpm -q --qf '%{VERSION}-%{RELEASE}' kf6-kio-core) && devel+=("kf6-kio-devel-${ver}")

if ! dnf5 install -y --setopt=install_weak_deps=False --skip-unavailable \
    cmake gcc-c++ extra-cmake-modules "${devel[@]}"; then
    echo "WARNING: lox-taskbarmenu skipped: no -devel packages matching the base image"
    exit 0
fi

if ! cmake -S /src -B /build -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF; then
    echo "::warning::lox-taskbarmenu skipped: CMake can't find a dependency (see above)"
    exit 0
fi
cmake --build /build -j"$(nproc)"
DESTDIR=/out cmake --install /build
find /out -type f
