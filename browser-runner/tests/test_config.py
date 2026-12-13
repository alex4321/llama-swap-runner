import argparse

from browser_runner.config import load_config


def _cli(**overrides) -> argparse.Namespace:
    base = dict(
        host=None,
        port=None,
        browser=None,
        browser_args=None,
        user_data_dir=None,
        idle_timeout=None,
        startup_timeout=None,
        headless=None,
        no_sandbox=None,
        log_level=None,
        config=None,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def test_defaults():
    cfg = load_config(env={})
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 9222
    assert cfg.browser == "google-chrome"
    assert cfg.headless is False
    assert cfg.no_sandbox is True
    assert cfg.idle_timeout == 300.0


def test_env_override_and_coercion():
    cfg = load_config(
        env={
            "BROWSER_RUNNER_PORT": "1234",
            "BROWSER_RUNNER_HEADLESS": "true",
            "BROWSER_RUNNER_IDLE_TIMEOUT": "42",
        }
    )
    assert cfg.port == 1234
    assert cfg.headless is True
    assert cfg.idle_timeout == 42.0


def test_browser_args_string_split():
    cfg = load_config(env={"BROWSER_RUNNER_BROWSER_ARGS": "--disable-gpu --lang=en"})
    assert cfg.browser_args == ("--disable-gpu", "--lang=en")


def test_toml_override(tmp_path):
    toml = tmp_path / "config.toml"
    toml.write_text('[browser_runner]\nport = 5555\nbrowser = "chromium"\n')
    cfg = load_config(env={}, config_path=toml)
    assert cfg.port == 5555
    assert cfg.browser == "chromium"


def test_precedence_cli_beats_env_beats_toml(tmp_path):
    toml = tmp_path / "config.toml"
    toml.write_text("[browser_runner]\nport = 5555\n")
    cfg = load_config(
        cli=_cli(port=7777, config=str(toml)),
        env={"BROWSER_RUNNER_PORT": "1234"},
    )
    assert cfg.port == 7777


def test_precedence_env_beats_toml(tmp_path):
    toml = tmp_path / "config.toml"
    toml.write_text("[browser_runner]\nport = 5555\n")
    cfg = load_config(cli=_cli(config=str(toml)), env={"BROWSER_RUNNER_PORT": "1234"})
    assert cfg.port == 1234


def test_toml_top_level_section(tmp_path):
    toml = tmp_path / "config.toml"
    toml.write_text("port = 6060\n")  # no [browser_runner] wrapper
    cfg = load_config(env={}, config_path=toml)
    assert cfg.port == 6060


def test_headless_cli_flag(tmp_path):
    # Default is headed; the CLI flag must still be able to force headless.
    cfg = load_config(cli=_cli(headless=True), env={})
    assert cfg.headless is True
