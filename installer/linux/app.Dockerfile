# Framewright in a container, for computers with a Linux that is too old for the .deb. Needs the .deb in dist:
#   docker build -t framewright -f installer/linux/app.Dockerfile dist
#   xhost +local:     then
#   docker run --rm -e DISPLAY -v /tmp/.X11-unix:/tmp/.X11-unix --device /dev/dri -v "$HOME/Videos:/home/editor/Videos" -v framewright:/home/editor/.local ghcr.io/philrome/framewright
# shortcut: no sound, because every desktop passes it on in another way.
FROM ubuntu:24.04
LABEL org.opencontainers.image.source="https://github.com/philrome/framewright" org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.description="Framewright, a free video editor, with everything it needs to run on Linux"
COPY framewright_*_amd64.deb /tmp/framewright.deb
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends /tmp/framewright.deb libgl1-mesa-dri libglx-mesa0 espeak-ng \
    && rm -rf /tmp/framewright.deb /var/lib/apt/lists/* && useradd -m editor && install -d -o editor -g editor /home/editor/Videos /home/editor/.local
USER editor
WORKDIR /home/editor
ENTRYPOINT ["framewright"]
