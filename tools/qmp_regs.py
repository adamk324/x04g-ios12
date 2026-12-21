#!/usr/bin/env python3
"""Print QEMU guest registers over QMP, then quit QEMU.

Usage: python qmp_regs.py [port]
"""
import json
import socket
import sys

port = int(sys.argv[1]) if len(sys.argv) > 1 else 4444
s = socket.create_connection(("127.0.0.1", port), timeout=15)
f = s.makefile("rw")


def call(cmd, **args):
    f.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
    f.flush()
    while True:
        r = json.loads(f.readline())
        if "return" in r or "error" in r:
            return r


f.readline()                      # QMP greeting
call("qmp_capabilities")
r = call("human-monitor-command", **{"command-line": "info registers -a"})
print(r.get("return", r))
for cmd in sys.argv[2:]:
    r = call("human-monitor-command", **{"command-line": cmd})
    print(r.get("return", r))
call("quit")
