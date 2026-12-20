"""Locally executed setup recipes. No API credentials pass through the website."""

import json


def claude_windows_setup(base: str) -> str:
    """Install if missing, preserve settings, store the key with Windows DPAPI."""
    # The helper is deliberately a readable command: no opaque encoded payload.
    # Check the effective URL before releasing a secret to a client process.
    helper = (
        'powershell.exe -NoProfile -NonInteractive -Command "'
        "$ErrorActionPreference='Stop'; "
        "if ($env:ANTHROPIC_BASE_URL -ne '" + base.replace("'", "''") + "') { throw 'Unexpected API endpoint' }; "
        "$secret=Get-Content -Raw -LiteralPath (Join-Path $env:LOCALAPPDATA 'Neuronych\\claude-code.key') "
        "| ConvertTo-SecureString; "
        "[System.Net.NetworkCredential]::new('', $secret).Password"
        '"'
    )
    template = r'''& {
    $ErrorActionPreference = 'Stop'
    $base = '__BASE__'
    $model = '__MODEL__'
    $helper = '__HELPER__'
    $config = $env:CLAUDE_CONFIG_DIR
    if (-not $config) { $config = Join-Path $HOME '.claude' }
    $settings = Join-Path $config 'settings.json'
    $vault = Join-Path $env:LOCALAPPDATA 'Neuronych'
    $keyFile = Join-Path $vault 'claude-code.key'
    function Refresh-ClaudePath {
        $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
        $env:Path += ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        $env:Path += ';' + (Join-Path $HOME '.local\bin')
    }
    Refresh-ClaudePath
    if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw 'Windows Package Manager (winget) is required. Install Claude Code from the official site.'
        }
        winget install --id Anthropic.ClaudeCode --exact --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { throw 'Claude Code installation failed.' }
        Refresh-ClaudePath
    }
    if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
        throw 'Claude Code is installed but not accessible. Open a new PowerShell and run setup again.'
    }
    $cfg = [pscustomobject]@{}
    if (Test-Path -LiteralPath $settings) {
        $cfg = Get-Content -Raw -LiteralPath $settings | ConvertFrom-Json
        if ($cfg -isnot [pscustomobject]) { throw 'Existing settings.json is not a JSON object.' }
    }
    if ($null -eq $cfg.env) {
        $cfg | Add-Member -NotePropertyName env -NotePropertyValue ([pscustomobject]@{}) -Force
    }
    if ($cfg.env -isnot [pscustomobject]) { throw 'Existing settings.env must be an object.' }
    if (($cfg.apiKeyHelper -and $cfg.apiKeyHelper -ne $helper) -or
        ($cfg.env.ANTHROPIC_BASE_URL -and $cfg.env.ANTHROPIC_BASE_URL -ne $base) -or
        $cfg.env.ANTHROPIC_AUTH_TOKEN -or $cfg.env.ANTHROPIC_API_KEY) {
        Write-Host 'An existing Claude provider is configured. A backup will be created.'
        if ((Read-Host 'Switch to Neuronych? [y/N]') -ne 'y') { return }
    }
    foreach ($flag in @('CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY')) {
        if ([Environment]::GetEnvironmentVariable($flag) -or $cfg.env.$flag) {
            throw 'A cloud provider is selected. Disable it in Claude Code before switching.'
        }
    }
    $secret = Read-Host 'Neuronych API key (hidden)' -AsSecureString
    if ($secret.Length -eq 0) { throw 'API key cannot be empty.' }
    [IO.Directory]::CreateDirectory($vault) | Out-Null
    [IO.Directory]::CreateDirectory($config) | Out-Null
    $utf8 = [Text.UTF8Encoding]::new($false)
    if (Test-Path -LiteralPath $settings) {
        $backup = $settings + '.neuronych-' + [guid]::NewGuid().ToString('N') + '.bak'
    }
    $cfg | Add-Member -NotePropertyName apiKeyHelper -NotePropertyValue $helper -Force
    $cfg | Add-Member -NotePropertyName model -NotePropertyValue $model -Force
    $cfg.env | Add-Member -NotePropertyName ANTHROPIC_BASE_URL -NotePropertyValue $base -Force
    $cfg.env | Add-Member -NotePropertyName ANTHROPIC_API_KEY -NotePropertyValue '' -Force
    $cfg.env | Add-Member -NotePropertyName ANTHROPIC_AUTH_TOKEN -NotePropertyValue '' -Force
    $cfg.env | Add-Member -NotePropertyName ANTHROPIC_MODEL -NotePropertyValue $model -Force
    $cfg.env | Add-Member -NotePropertyName CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC -NotePropertyValue '1' -Force
    $secretText = ConvertFrom-SecureString -SecureString $secret
    [IO.File]::WriteAllText($keyFile, $secretText, $utf8)
    $secret.Dispose()
    $tmp = $settings + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
    [IO.File]::WriteAllText($tmp, ($cfg | ConvertTo-Json -Depth 100), $utf8)
    if (Test-Path -LiteralPath $settings) {
        [IO.File]::Replace($tmp, $settings, $backup)
    } else {
        [IO.File]::Move($tmp, $settings)
    }
    Write-Host 'Neuronych configured. You can reopen Claude Code without entering your key again.'
    claude --model $model
}'''
    return template.replace("__BASE__", base.replace("'", "''")).replace("__HELPER__", helper.replace("'", "''"))


def claude_desktop_profile(base: str) -> str:
    """Official non-secret import profile; enter the key only in Claude Desktop."""
    return json.dumps({
        "inferenceProvider": "gateway",
        "inferenceCredentialKind": "static",
        "inferenceGatewayBaseUrl": base,
        "inferenceGatewayAuthScheme": "bearer",
        "inferenceModels": [{"id": "__MODEL__"}],
        "toolSearchEnabled": False,
    }, indent=2)


def claude_unix_setup(base: str) -> str:
    """Set up a persistent user key helper with private POSIX permissions."""
    script = r'''(
set -euo pipefail
command -v python3 >/dev/null || { echo "Python 3 is required for safe JSON setup."; exit 1; }
export PATH="$HOME/.local/bin:$PATH"
if ! command -v claude >/dev/null; then
    curl -fsSL https://claude.ai/install.sh | bash
fi
command -v claude >/dev/null || { echo "Claude Code was not found after install."; exit 1; }
python3 - <<'PY'
import getpass
import json
import os
import pathlib
import shlex
import tempfile
import uuid

base = __BASE_JSON__
model = "__MODEL__"
home = pathlib.Path.home()
config = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
settings = config / "settings.json"
vault = home / ".local" / "share" / "neuronych"
keyfile = vault / "claude-code.key"
helper = 'test "$ANTHROPIC_BASE_URL" = ' + shlex.quote(base) + ' && cat -- ' + shlex.quote(str(keyfile))
cfg = json.loads(settings.read_text()) if settings.exists() else {}
if not isinstance(cfg, dict):
    raise SystemExit("Existing settings.json is not a JSON object.")
env = cfg.setdefault("env", {})
if not isinstance(env, dict):
    raise SystemExit("Existing settings.env must be an object.")
with open("/dev/tty", "r") as tty:
    conflict = (
        cfg.get("apiKeyHelper") not in (None, "", helper)
        or env.get("ANTHROPIC_BASE_URL") not in (None, "", base)
        or env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY")
    )
    if conflict:
        print("Existing provider. A backup will be created. Switch to Neuronych? [y/N]", flush=True)
        if tty.readline().strip().lower() != "y":
            raise SystemExit(1)
for flag in ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"):
    if os.environ.get(flag) or env.get(flag):
        raise SystemExit("Disable the selected cloud provider first.")
key = getpass.getpass("Neuronych API key (hidden): ")
if not key.strip():
    raise SystemExit("API key cannot be empty.")
vault.mkdir(parents=True, mode=0o700, exist_ok=True)
if vault.is_symlink() or vault.stat().st_uid != os.getuid():
    raise SystemExit("Unsafe credential directory.")
vault.chmod(0o700)
config.mkdir(parents=True, exist_ok=True)
if settings.exists():
    backup = settings.with_name(settings.name + ".neuronych-" + uuid.uuid4().hex + ".bak")
    with backup.open("x") as out:
        os.chmod(backup, 0o600)
        out.write(settings.read_text())
def atomic_private_write(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as out:
            out.write(data)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
cfg.update(apiKeyHelper=helper, model=model)
env.update(
    ANTHROPIC_BASE_URL=base, ANTHROPIC_MODEL=model,
    ANTHROPIC_API_KEY="", ANTHROPIC_AUTH_TOKEN="",
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
)
atomic_private_write(keyfile, key)
atomic_private_write(settings, json.dumps(cfg, indent=2) + "\n")
print("Neuronych configured. You can reopen Claude Code without entering your key again.")
PY
claude --model "__MODEL__"
)'''
    # The local private key file is owner-readable, not encrypted.
    return script.replace("__BASE_JSON__", json.dumps(base))
