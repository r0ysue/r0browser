#!/bin/sh
# Without a command the image starts one fingerprinted browser and keeps it
# running. With a command it runs that command, so the image also works as a
# base for scripts that drive the browser through the wrapper. `r0btest` is the
# quick test: it starts a browser, shows what a page sees and exits.
set -e

if [ "$#" -gt 0 ]; then
  if [ "$1" = "r0btest" ]; then
    shift
    exec python /opt/r0browser/r0btest.py "$@"
  fi
  exec "$@"
fi

exec python /opt/r0browser/serve.py
