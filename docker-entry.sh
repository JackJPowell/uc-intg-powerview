#!/bin/bash
set -e
cd /app
exec /opt/venv/bin/python -u intg-powerview/driver.py "$@"
