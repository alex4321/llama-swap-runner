from browser_runner.proxy import rewrite_cdp_urls, rewrite_netloc


def test_rewrite_netloc_preserves_scheme_and_path():
    assert (
        rewrite_netloc("ws://127.0.0.1:9999/devtools/page/ABC", "127.0.0.1", 9222)
        == "ws://127.0.0.1:9222/devtools/page/ABC"
    )


def test_rewrite_netloc_changes_host():
    assert (
        rewrite_netloc("ws://localhost:9999/devtools/browser/X", "10.0.0.5", 8080)
        == "ws://10.0.0.5:8080/devtools/browser/X"
    )


def test_rewrite_cdp_urls_in_object():
    payload = {
        "webSocketDebuggerUrl": "ws://127.0.0.1:9999/devtools/browser/X",
        "Browser": "Chrome/120",
    }
    out = rewrite_cdp_urls(payload, "127.0.0.1", 9222)
    assert out["webSocketDebuggerUrl"] == "ws://127.0.0.1:9222/devtools/browser/X"
    assert out["Browser"] == "Chrome/120"


def test_rewrite_cdp_urls_in_list():
    payload = [
        {"webSocketDebuggerUrl": "ws://127.0.0.1:9999/devtools/page/A"},
        {"webSocketDebuggerUrl": "ws://127.0.0.1:9999/devtools/page/B"},
    ]
    out = rewrite_cdp_urls(payload, "127.0.0.1", 9222)
    assert out[0]["webSocketDebuggerUrl"] == "ws://127.0.0.1:9222/devtools/page/A"
    assert out[1]["webSocketDebuggerUrl"] == "ws://127.0.0.1:9222/devtools/page/B"


def test_rewrite_cdp_urls_nested_and_passthrough():
    payload = {
        "outer": {"webSocketDebuggerUrl": "ws://127.0.0.1:1/x"},
        "count": 5,
        "none": None,
        "title": "keep me",
    }
    out = rewrite_cdp_urls(payload, "h", 2)
    assert out["outer"]["webSocketDebuggerUrl"] == "ws://h:2/x"
    assert out["count"] == 5
    assert out["none"] is None
    assert out["title"] == "keep me"


def test_non_ws_keys_are_not_rewritten():
    payload = {"devtoolsFrontendUrl": "devtools://devtools/bundled/inspector.html", "url": "x"}
    out = rewrite_cdp_urls(payload, "h", 2)
    assert out["devtoolsFrontendUrl"] == "devtools://devtools/bundled/inspector.html"
    assert out["url"] == "x"


def test_scalars_pass_through():
    assert rewrite_cdp_urls("plain", "h", 2) == "plain"
    assert rewrite_cdp_urls(42, "h", 2) == 42
