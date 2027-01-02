"""Run the repository's offline checks, with optional packaged and browser suites."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
BROWSER = ("test_firefox.py", "test_multiserver_firefox.py")
PACKAGED = ("test_pyz_main.py", "test_attach.py", "test_setup.py")
FAST = ("contracts", "python", "node")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*FAST, "smoke", "firefox", "all"):
        parser.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    selected = {name for name, enabled in vars(args).items() if enabled} or set(FAST)
    if args.all:
        selected.update((*FAST, "smoke", "firefox"))

    results = []
    python = sys.executable

    def run(label, *cmd):
        print(f"\n--- {label} ---", flush=True)
        try:
            code = subprocess.run(cmd, cwd=ROOT, env=env).returncode
        except OSError as exc:
            print(exc, file=sys.stderr)
            code = 1
        results.append((label, code))
        return code == 0

    with tempfile.TemporaryDirectory(prefix="bridge-tests-") as tmp:
        env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp)
        if "contracts" in selected:
            run("Generated contracts", python, "generate_operations.py", "--check")
            run("Public hygiene", python, "-m", "unittest", "-q", "test_public_hygiene.py")
        if "python" in selected:
            skip = {*BROWSER, *PACKAGED}
            if "contracts" in selected:
                skip.add("test_public_hygiene.py")
            tests = sorted(p.name for p in ROOT.glob("test_*.py") if p.name not in skip)
            run("Python unit tests", python, "-m", "unittest", "-q", *tests)
        if "node" in selected:
            for path in sorted([*ROOT.glob("test_*.js"), *ROOT.glob("test_*.mjs")]):
                run(path.name, "node", path.name)
        if "smoke" in selected and run("Build", python, "build.py"):
            env.pop("PYTHONDONTWRITEBYTECODE", None)
            run("Packaged launcher, attach and setup", python, "-m", "unittest", "-q", *PACKAGED)
            for mode in ("", "--direct", "--tls"):
                run(f"Smoke {mode}".strip(), python, "smoke_mcp.py", *mode.split())
        if "firefox" in selected:
            for name in BROWSER:
                run(name, python, name)

    print("\nResult  Suite")
    for label, code in results:
        print(f"{'FAIL' if code else 'PASS':6}  {label}")
    return int(not results or any(code for _, code in results))


if __name__ == "__main__":
    sys.exit(main())
