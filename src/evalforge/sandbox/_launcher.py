"""Tiny stdlib-only launcher: apply rlimits, then exec the target.

Run as a script (never imported) so we avoid `preexec_fn`, which is unsafe in
multi-threaded parents.

usage: _launcher.py CPU_SECONDS MEMORY_BYTES FSIZE_BYTES -- CMD [ARGS...]
"""

import os
import resource
import sys


def main(argv: list[str]) -> None:
    cpu, mem, fsize = int(argv[1]), int(argv[2]), int(argv[3])
    if argv[4] != "--":
        sys.exit(125)
    cmd = argv[5:]

    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))  # SIGXCPU, then SIGKILL
    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    os.execv(cmd[0], cmd)


if __name__ == "__main__":
    main(sys.argv)
