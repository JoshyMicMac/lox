# Lox image: a thin layer on top of Bazzite (Fedora Atomic KDE / Kinoite).
#
# BASE_IMAGE is set per variant by the GitHub Actions matrix (.github/workflows/build.yml):
#   lox         <- ghcr.io/ublue-os/bazzite:stable@sha256:...              (AMD / Intel)
#   lox-nvidia  <- ghcr.io/ublue-os/bazzite-nvidia-open:stable@sha256:...  (NVIDIA, incl. hybrid laptops)
# Currently FROZEN to one Bazzite build (digest pin, see build.yml): no kernel/driver updates.
# Kernel, Mesa, KDE, NVIDIA drivers, Steam, gamescope, umu-launcher and winetricks
# all come from Bazzite. We only add the Windows-app integration on top.
ARG BASE_IMAGE="ghcr.io/ublue-os/bazzite:stable"

# lox-mouse (Windows pointer acceleration): compiled and tested here, only the
# binary goes into the image. Built in a copy of the base image so glibc always matches.
FROM ${BASE_IMAGE} AS lox-mouse-build
COPY src/lox-mouse /src
RUN dnf5 install -y gcc glibc-devel kernel-headers && \
    cd /src && \
    gcc -O2 -Wall -Wextra -o /test_ballistics test_ballistics.c -lm && \
    /test_ballistics golden.txt && \
    gcc -O2 -Wall -Wextra -o /lox-mouse lox-mouse.c -lm

# lox-taskbarmenu (right-click taskbar -> Task Manager): a Plasma plugin, built in
# a copy of the base image so it matches that image's exact Plasma/Qt versions.
FROM ${BASE_IMAGE} AS lox-plasma-build
COPY src/lox-taskbarmenu /src
RUN bash /src/build-in-image.sh

# Allow build scripts to be referenced without being copied into the final image
FROM scratch AS ctx
COPY build_files /
COPY system_files /system_files
COPY --from=lox-mouse-build /lox-mouse /bin/lox-mouse
COPY --from=lox-plasma-build /out /plasma

# Base Image
FROM ${BASE_IMAGE}
# Re-declared so build.sh can record which base this image was built from,
# and so branding.sh knows the image's name (lox / lox-nvidia) and owner.
ARG BASE_IMAGE
ARG IMAGE_NAME="lox"
ARG IMAGE_VENDOR="joshymicmac"

### MODIFICATIONS
## All changes live in build_files/build.sh and system_files/.
RUN --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=cache,dst=/var/cache \
    --mount=type=cache,dst=/var/log \
    --mount=type=tmpfs,dst=/tmp \
    /ctx/build.sh

### LINTING
## Verify final image and contents are correct.
RUN bootc container lint
