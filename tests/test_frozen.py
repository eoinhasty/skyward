"""The bundled server's entry point: it reads its arguments as `python -m` would."""

from skyward.frozen import module_and_args


def test_runs_the_launcher_by_default():
    assert module_and_args(["--shell", "--port=47399"]) == ("skyward.launcher", ["--shell", "--port=47399"])
    assert module_and_args([]) == ("skyward.launcher", [])


def test_runs_a_module_like_python():
    argv = ["-E", "-s", "-m", "skyward.launch.update_check", "Default"]
    assert module_and_args(argv) == ("skyward.launch.update_check", ["Default"])
    assert module_and_args(["-m", "skyward.launcher", "--setup"]) == ("skyward.launcher", ["--setup"])
