#!/bin/sh
set -eu
/bin/sh /opt/project-dev/check.sh controls
cd /opt/project-dev
python3 -B controls.py
