#!/bin/sh
set -eu
/bin/sh /opt/project-dev/check.sh controls
python3 -B -E /opt/project-dev/stressfrei/controls.py
