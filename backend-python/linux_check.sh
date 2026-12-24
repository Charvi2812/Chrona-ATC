#!/bin/bash
set -eu
cd "$(dirname "$0")"
python -B -m unittest discover -q
python -B check_mail_socket.py
python -B check_linux.py
