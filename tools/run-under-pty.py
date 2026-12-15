#!/usr/bin/env python3
"""Run a command with a pty as its stdio, teeing everything to a log file.

Why: a Windows GUI program launched through wine without a console gets an
invalid stdout handle, so writes fail with `Invalid handle` (we saw ~2,400
`java/io/IOException: Invalid handle` from the JVM/game logging that way, and
the game's own error log stayed empty). Giving the child a real pty makes wine
hand it a console, which restores that logging.

usage:
  tools/run-under-pty.py --log FILE [-e NAME=VALUE]... -- CMD [ARGS...]

The exit status mirrors the child's (128+signal when it was killed).
"""

import argparse
import os
import pty
import select
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", required=True, help="file to append the output to")
    parser.add_argument("-e", "--env", action="append", default=[], metavar="NAME=VALUE")
    parser.add_argument("cmd", nargs=argparse.REMAINDER)
    args = parser.parse_args()

    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        sys.exit("run-under-pty: no command")

    env = dict(os.environ)
    for item in args.env:
        name, _, value = item.partition("=")
        if not name:
            sys.exit(f"run-under-pty: bad env {item!r}")
        env[name] = value

    master, slave = pty.openpty()
    pid = os.fork()
    if pid == 0:
        os.setsid()
        os.dup2(slave, 0)
        os.dup2(slave, 1)
        os.dup2(slave, 2)
        if slave > 2:
            os.close(slave)
        os.close(master)
        try:
            os.execvpe(cmd[0], cmd, env)
        except OSError as exc:
            os.write(2, f"run-under-pty: cannot exec {cmd[0]}: {exc}\n".encode())
            os._exit(127)

    os.close(slave)
    with open(args.log, "ab", buffering=0) as log:
        while True:
            try:
                ready, _, _ = select.select([master], [], [], 0.5)
            except InterruptedError:
                continue
            if ready:
                try:
                    data = os.read(master, 1 << 16)
                except OSError:
                    break
                if not data:
                    break
                log.write(data)
            else:
                done, status = os.waitpid(pid, os.WNOHANG)
                if done:
                    # Final drain, then stop.
                    try:
                        while True:
                            data = os.read(master, 1 << 16)
                            if not data:
                                break
                            log.write(data)
                    except OSError:
                        pass
                    os.close(master)
                    return os.waitstatus_to_exitcode(status)
    _, status = os.waitpid(pid, 0)
    os.close(master)
    return os.waitstatus_to_exitcode(status)


if __name__ == "__main__":
    sys.exit(main())