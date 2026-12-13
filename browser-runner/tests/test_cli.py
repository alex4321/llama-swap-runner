import pytest

from browser_runner.cli import build_parser


def test_command_defaults_to_run():
    assert build_parser().parse_args([]).command == "run"


def test_options_after_command():
    args = build_parser().parse_args(["run", "--port", "9333", "--headless"])
    assert args.command == "run"
    assert args.port == 9333
    assert args.headless is True


def test_options_before_command():
    # Regression: flags placed before the command must not be dropped.
    args = build_parser().parse_args(["--port", "9333", "--headless", "run"])
    assert args.command == "run"
    assert args.port == 9333
    assert args.headless is True


def test_flag_after_command_wins_for_headed():
    args = build_parser().parse_args(["--port", "1", "run", "--headed"])
    assert args.headless is False


def test_status_and_stop_commands():
    assert build_parser().parse_args(["status"]).command == "status"
    assert build_parser().parse_args(["stop"]).command == "stop"


def test_invalid_command_rejected():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["bogus"])


def test_browser_args_is_repeatable():
    # Flag values start with '-', so the --browser-arg=FLAG (equals) form is used.
    args = build_parser().parse_args(
        ["run", "--browser-arg=--lang=en", "--browser-arg=--window-size=1,1"]
    )
    assert args.browser_args == ["--lang=en", "--window-size=1,1"]


def test_headless_headed_are_mutually_exclusive():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--headless", "--headed"])


def test_version_prints_and_exits(capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--version"])
    assert "browser-runner" in capsys.readouterr().out
