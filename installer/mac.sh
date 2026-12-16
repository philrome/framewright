#!/bin/bash
# Makes Framewright for Macs with an Apple chip, on such a Mac:   bash installer/mac.sh [test]
# Needs Xcode's command line tools, Homebrew and Python 3.12. With "test" it runs the tests before packing.
# FFmpeg and PyAV are built here without GPL parts, because PyAV's own copy contains x264 and x265.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "This needs a Mac with an Apple chip."; exit 1; }
export MACOSX_DEPLOYMENT_TARGET=15.0   # what OpenCV asks for
FFMPEG=n9.1 OUT="$PWD/build-mac/ffmpeg"
PARTS="nasm pkgconf lame opus svt-av1 dav1d libvpx openh264 kvazaar"   # none is GPL
brew list $PARTS >/dev/null 2>&1 || brew install --quiet $PARTS
if [ ! -d "$OUT/lib" ]; then
  mkdir -p build-mac
  git clone --quiet --depth 1 --branch "$FFMPEG" https://github.com/FFmpeg/FFmpeg.git build-mac/source
  (cd build-mac/source
   export PKG_CONFIG_PATH="$(brew --prefix)/lib/pkgconfig"
   ./configure --disable-autodetect --enable-zlib --enable-bzlib --enable-iconv --enable-securetransport --prefix="$OUT" --enable-shared --disable-static --disable-programs --disable-doc --disable-debug \
     --enable-videotoolbox --enable-audiotoolbox --enable-libmp3lame --enable-libopus --enable-libsvtav1 --enable-libdav1d --enable-libvpx --enable-libopenh264 --enable-libkvazaar \
     --extra-cflags="-I$(brew --prefix)/include" --extra-ldflags="-L$(brew --prefix)/lib"
   make -j"$(sysctl -n hw.ncpu)" >/dev/null && make install >/dev/null)
fi
[ -d .venv ] || python3.12 -m venv .venv
source .venv/bin/activate
pip install --quiet --upgrade pip
grep -v "^av==" requirements.txt > build-mac/requirements.txt
pip install --quiet -r build-mac/requirements.txt
pip install --quiet --no-deps faster-whisper==1.2.1
PKG_CONFIG_PATH="$OUT/lib/pkgconfig" pip install --quiet --no-binary av "$(grep -oE '^av==[0-9.]+' requirements.txt)"
python -c "import sys; sys.path.insert(0, 'installer'); import ffmpeg; wrong = ffmpeg.problem(); print(wrong or 'FFmpeg has no GPL parts.'); sys.exit(bool(wrong))"
failed=0
if [ "${1:-}" = test ]; then python -m pytest -q -ra -o faulthandler_timeout=120 -o faulthandler_exit_on_timeout=true --ignore tests/test_online.py || failed=1
  python -m pytest -q -ra tests/test_online.py || failed=1; fi   # last: macOS asks about the network during these, which takes the focus from the window
python installer/build.py
exit $failed
