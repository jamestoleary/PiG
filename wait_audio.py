import re
import subprocess
import sys
import time


def call(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=1)
    except (OSError, subprocess.SubprocessError):
        return None


def ready(targets):
    if targets == ["core"]:
        result = call("pw-cli", "info", "0")
        return result is not None and result.returncode == 0 and "PipeWire:Interface:Core" in result.stdout
    result = call("wpctl", "status", "--name")
    if result is None or result.returncode != 0:
        return False
    return all(re.search(rf"\b\d+\.\s+{re.escape(target)}(?:\s|$)", result.stdout) for target in targets)


if __name__ == "__main__":
    targets = sys.argv[1:]
    deadline = time.monotonic() + (100 if targets == ["core"] else 20)
    while targets and time.monotonic() < deadline:
        if ready(targets):
            sys.exit(0)
        time.sleep(0.25)
    print("PipeWire readiness timed out for " + ", ".join(targets), file=sys.stderr)
    sys.exit(1)
