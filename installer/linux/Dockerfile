# The Linux in which the app is tested and packaged. In the project folder:
#   docker build -t framewright-linux -f installer/linux/Dockerfile .
#   docker run --rm -v "${PWD}:/src:ro" -v "${PWD}/dist:/dist" framewright-linux test     (or: build)
FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    python3.12-venv python3-dev openbox fonts-noto-color-emoji binutils patchelf file ffmpeg espeak-ng libportaudio2 xvfb xauth xdotool imagemagick \
    libgl1 libegl1 libgl1-mesa-dri libglx-mesa0 libopengl0 libfontconfig1 libdbus-1-3 libxkbcommon0 libxkbcommon-x11-0 libglib2.0-0t64 \
    libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-randr0 libxcb-render-util0 libxcb-image0 libxcb-xinerama0 libxcb-xkb1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
COPY requirements.txt ./
COPY installer/ffmpeg.py installer/vendor* installer/
RUN python3.12 -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /venv/bin/pip install --no-cache-dir --no-deps faster-whisper==1.2.1 && /venv/bin/python installer/ffmpeg.py
# Ubuntu's PortAudio needs JACK, which needs more that many computers lack. This one only needs ALSA, which every desktop has.
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends gcc make dpkg-dev libasound2-dev && mkdir /portaudio && cd /portaudio \
    && apt-get source portaudio19 && cd portaudio19-* && ./configure --without-jack --without-oss --with-alsa --prefix=/opt/portaudio && make && make install
COPY installer/linux/run.sh /run.sh
ENTRYPOINT ["bash", "/run.sh"]
