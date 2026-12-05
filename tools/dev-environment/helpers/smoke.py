"""Run the portless checks behind the installed test command."""

import os

os.execv("/bin/sh", ["/bin/sh", __file__.rpartition("/")[0] + "/controls.sh"])
