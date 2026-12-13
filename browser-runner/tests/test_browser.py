from pathlib import Path
from typing import Any

from browser_runner.browser import BrowserManager
from browser_runner.config import Config


def make_config(tmp_path: Path, **overrides: Any) -> Config:
    params: dict[str, Any] = {
        "user_data_dir": tmp_path / "profile",
        "browser": "google-chrome",
        "headless": True,
        "no_sandbox": True,
    }
    params.update(overrides)
    return Config(**params)


def test_build_argv_headless(tmp_path):
    cfg = make_config(tmp_path)
    argv = BrowserManager(cfg).build_argv()
    assert argv[0] == "google-chrome"
    assert "--remote-debugging-port=0" in argv
    assert f"--user-data-dir={cfg.user_data_dir}" in argv
    assert "--headless=new" in argv
    assert "--no-sandbox" in argv
    assert argv[-1] == "about:blank"


def test_build_argv_headed_and_sandboxed(tmp_path):
    cfg = make_config(tmp_path, headless=False, no_sandbox=False)
    argv = BrowserManager(cfg).build_argv()
    assert "--headless=new" not in argv
    assert "--no-sandbox" not in argv


def test_build_argv_includes_extra_args(tmp_path):
    cfg = make_config(tmp_path, browser_args=("--lang=en", "--window-size=800,600"))
    argv = BrowserManager(cfg).build_argv()
    assert "--lang=en" in argv
    assert "--window-size=800,600" in argv


def test_cmdline_matches_real_browser(tmp_path):
    cfg = make_config(tmp_path)
    mgr = BrowserManager(cfg)
    cmdline = (
        f"google-chrome --remote-debugging-port=0 "
        f"--user-data-dir={cfg.user_data_dir} --headless=new"
    )
    assert mgr.cmdline_matches(cmdline) is True


def test_cmdline_rejects_unrelated_processes(tmp_path):
    cfg = make_config(tmp_path)
    mgr = BrowserManager(cfg)
    assert mgr.cmdline_matches("sleep 300") is False
    assert mgr.cmdline_matches("") is False
    # A browser without OUR profile dir must not match (recycled-PID guard).
    assert (
        mgr.cmdline_matches("google-chrome --remote-debugging-port=0 --user-data-dir=/other")
        is False
    )


def test_is_alive_false_for_recycled_pid(tmp_path):
    cfg = make_config(tmp_path)
    cfg.user_data_dir.mkdir(parents=True)
    (cfg.user_data_dir / "browser-runner.pid").write_text("999999")
    # The PID exists but belongs to an unrelated process.
    mgr = BrowserManager(cfg, read_cmdline=lambda pid: "sleep 300")
    assert mgr.is_alive() is False


def test_is_alive_true_for_our_browser(tmp_path):
    cfg = make_config(tmp_path)
    cfg.user_data_dir.mkdir(parents=True)
    (cfg.user_data_dir / "browser-runner.pid").write_text("12345")
    cmdline = f"google-chrome --remote-debugging-port=0 --user-data-dir={cfg.user_data_dir}"
    mgr = BrowserManager(cfg, read_cmdline=lambda pid: cmdline)
    assert mgr.is_alive() is True


def test_is_alive_false_when_process_gone(tmp_path):
    cfg = make_config(tmp_path)
    cfg.user_data_dir.mkdir(parents=True)
    (cfg.user_data_dir / "browser-runner.pid").write_text("999999")
    mgr = BrowserManager(cfg, read_cmdline=lambda pid: None)
    assert mgr.is_alive() is False


def test_is_alive_false_without_pidfile(tmp_path):
    cfg = make_config(tmp_path)
    mgr = BrowserManager(cfg)
    assert mgr.is_alive() is False


def test_read_devtools_port(tmp_path):
    cfg = make_config(tmp_path)
    cfg.user_data_dir.mkdir(parents=True)
    (cfg.user_data_dir / "DevToolsActivePort").write_text("38931\n/devtools/browser/xyz")
    assert BrowserManager(cfg).read_devtools_port() == 38931


def test_read_devtools_port_missing(tmp_path):
    cfg = make_config(tmp_path)
    assert BrowserManager(cfg).read_devtools_port() is None


def test_read_devtools_port_malformed(tmp_path):
    cfg = make_config(tmp_path)
    cfg.user_data_dir.mkdir(parents=True)
    (cfg.user_data_dir / "DevToolsActivePort").write_text("not-a-number")
    assert BrowserManager(cfg).read_devtools_port() is None
