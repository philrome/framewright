#!/bin/bash
# test [arguments of pytest], build, or any command. Works on a copy, so nothing is written into the project.
set -e
mkdir -p /work/app && cd /work/app
cp -r /src/framewright /src/tests /src/installer /src/docs /src/README.md /src/LICENSE /src/requirements.txt /src/pytest.ini .
export PATH="/venv/bin:$PATH" LANG=C.UTF-8 LIBGL_ALWAYS_SOFTWARE=1 QT_QPA_PLATFORM=xcb
case "$1" in
  test) shift; Xvfb :9 -screen 0 2560x1440x24 2>/dev/null & export DISPLAY=:9; sleep 1; openbox 2>/dev/null & sleep 1; python -m pytest -q -p no:cacheprovider "$@" ;;
  build) QT_QPA_PLATFORM=offscreen python installer/build.py && cp dist/* /dist/ ;;
  *) exec "$@" ;;
esac
