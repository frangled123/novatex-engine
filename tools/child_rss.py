#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Minimal -S launcher so an engine never inherits a PDF reader's large RSS floor."""
import os
import sys


def main():
    # stdout is a private numeric result channel. Send tool output to the parent's
    # stderr pipe. No shell, argument interpolation or PATH substitution.
    args = sys.argv[1:]
    child = os.posix_spawn(args[0], args, os.environ, file_actions=[(os.POSIX_SPAWN_DUP2, 2, 1)])
    _, status, usage = os.wait4(child, 0)
    print(os.waitstatus_to_exitcode(status), usage.ru_maxrss)


if __name__ == "__main__":
    main()
