"""Decides which options the tool runner may pass to nmap, curl and tshark.

All three can run scripts or read and write files through some options, so only
the options listed here are accepted.
"""
import re
from typing import List

MAX_ARGS = 10
MAX_PACKETS = 100

_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})(?:/\d{1,2})?")
_PORTS = re.compile(r"\d{1,5}(?:-\d{1,5})?(?:,\d{1,5}(?:-\d{1,5})?){0,30}")
_URL = re.compile(r"https?://[A-Za-z0-9\[][^\s\"'<>\\]{0,2000}")
_INTERFACE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

NMAP_FLAGS = {"-sn", "-sT", "-sV", "-Pn", "-F", "-n", "-T2", "-T3", "-T4"}
CURL_FLAGS = {"-I", "-i", "-s", "-S", "-v", "-L"}


class ToolArgsError(ValueError):
    pass


def _flags_and_target(args, flags, target, name, with_ports=False):
    targets, i = [], 0
    while i < len(args):
        arg = args[i]
        if with_ports and arg == "-p":
            i += 1
            if i >= len(args) or not _PORTS.fullmatch(args[i]):
                raise ToolArgsError("-p needs ports such as 80 or 1-1000.")
        elif arg.startswith("-"):
            if arg not in flags:
                raise ToolArgsError(f"Option {arg!r} is not allowed for {name}.")
        elif target.fullmatch(arg):
            targets.append(arg)
        else:
            raise ToolArgsError(f"{arg!r} is not a valid target for {name}.")
        i += 1
    if len(targets) != 1:
        raise ToolArgsError(f"{name} needs exactly one target.")


def check_args(tool_id: str, args: List[str]) -> List[str]:
    """Returns the arguments to run, or raises ToolArgsError."""
    if tool_id not in ("nmap", "curl", "tshark"):
        raise ToolArgsError("Only nmap, curl and tshark can be run here.")
    if len(args) > MAX_ARGS:
        raise ToolArgsError(f"At most {MAX_ARGS} arguments are allowed.")
    # -q must come first: it stops curl reading ~/.curlrc, which can set any option.
    prefix = ["-q"] if tool_id == "curl" else []
    if args == ["--version"] or (tool_id == "tshark" and args == ["-D"]):
        return prefix + args
    if tool_id == "nmap":
        _flags_and_target(args, NMAP_FLAGS, _HOST, "nmap", with_ports=True)
    elif tool_id == "curl":
        _flags_and_target(args, CURL_FLAGS, _URL, "curl")
    elif not (len(args) == 4 and args[0] == "-i" and _INTERFACE.fullmatch(args[1]) and args[2] == "-c"
              and re.fullmatch(r"[0-9]{1,3}", args[3]) and 1 <= int(args[3]) <= MAX_PACKETS):
        raise ToolArgsError(f"tshark accepts --version, -D, or -i <interface> -c <1-{MAX_PACKETS}>.")
    return prefix + args
