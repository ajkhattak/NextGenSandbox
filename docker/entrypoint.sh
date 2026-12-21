#!/usr/bin/env bash
# Entry point of the NextGenSandbox image: loads the Sandbox environment
# (sandbox_activate.sh), then runs the command given.
#
#   docker run ... IMAGE --conf --run -i my_project.yaml   # options go to sandbox
#   docker run ... IMAGE sandbox validate -i my_project.yaml
#   docker run -it ... IMAGE                               # a shell, environment loaded
#
# Guide: docs/container.md

# The activation messages are shown only if it fails.
sandbox_log="$(mktemp)"
if ! source /opt/sandbox/sandbox_activate.sh >"$sandbox_log" 2>&1; then
    cat "$sandbox_log" >&2
    rm -f "$sandbox_log"
    exit 1
fi
rm -f "$sandbox_log"
unset sandbox_log

if [ "$#" -eq 0 ]; then
    set -- bash
elif [ "${1#-}" != "$1" ]; then
    set -- sandbox "$@"
fi
exec "$@"
