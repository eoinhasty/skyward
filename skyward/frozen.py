"""The bundled server's entry point (the app's own copy of Python, built with PyInstaller: src-tauri/server.spec).

It runs like `python [-E] [-s] -m MODULE ARGS...`, so code that starts `sys.executable -m ...` (the update
check, a restart) works the same frozen. Without -m it runs the launcher: `skyward-server --shell --port=N`."""

import runpy
import sys

DEFAULT = "skyward.launcher"


def module_and_args(argv):
    """argv after the program -> (module, its argv[1:]). Python's own -E, -s and -u mean nothing here."""
    args = list(argv)
    while args and args[0] in ("-E", "-s", "-u"):
        args.pop(0)
    if len(args) >= 2 and args[0] == "-m":
        return args[1], args[2:]
    return DEFAULT, args


def main():
    module, args = module_and_args(sys.argv[1:])
    sys.argv = [module] + args
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
