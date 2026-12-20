"""Offline regression checks for copy-ready persistent Claude setup."""
import html
import re

from app.api.agent_guides import render_agent_guides


def test_claude_windows_setup_persists_key_and_refreshes_path():
    rendered = render_agent_guides("https://example.test", "ru", {"claude-sonnet-5-5"})
    card = html.unescape(rendered.split('id="agent-claude-code"', 1)[1].split("</details>", 1)[0])
    assert "winget install" in card
    assert "ConvertFrom-SecureString" in card
    assert "apiKeyHelper" in card
    assert "settings.json" in card
    assert "CLAUDE_CONFIG_DIR" in card
    assert "https://example.test/agents" in card
    assert "GetEnvironmentVariable" in card
    assert "claude-sonnet-5-5" in card
    assert "SetEnvironmentVariable" not in card


def test_desktop_includes_supported_gateway_configuration():
    rendered = render_agent_guides("https://example.test", "en", {"claude-sonnet-5-5"})
    card = html.unescape(rendered.split('id="agent-claude-desktop"', 1)[1].split("</details>", 1)[0])
    assert "Configure Third-Party Inference" in card
    assert "Static API key" in card
    assert "https://example.test/agents" in card
    assert "inferenceGatewayBaseUrl" in card
    assert "claude-sonnet-5-5" in card
    assert not re.search(r'inferenceGatewayApiKey\s*["\']?\s*:', card)
