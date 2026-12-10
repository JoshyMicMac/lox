# Lox image: a thin layer on top of Bazzite (Fedora Atomic KDE / Kinoite).
#
# BASE_IMAGE is set per variant by the GitHub Actions matrix (.github/workflows/build.yml):
#   lox         <- ghcr.io/ublue-os/bazzite:stable              (AMD / Intel)
#   lox-nvidia  <- ghcr.io/ublue-os/bazzite-nvidia-open:stable  (NVIDIA, incl. hybrid laptops)
# Kernel, Mesa, KDE, NVIDIA drivers, Steam, gamescope, umu-launcher and winetricks
# all come from Bazzite. We only add the Windows-app integration on top.
ARG BASE_IMAGE="ghcr.io/ublue-os/bazzite:stable"

# Allow build scripts to be referenced without being copied into the final image
FROM scratch AS ctx
COPY build_files /
COPY system_files /system_files

# Base Image
FROM ${BASE_IMAGE}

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
