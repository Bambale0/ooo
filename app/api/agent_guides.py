"""Copy-ready, partner-safe setup recipes for third-party agents.

Only currently published text contracts are offered. The browser never accepts a key.
"""

import json
from html import escape

from app.api.agent_setup import claude_desktop_profile, claude_unix_setup, claude_windows_setup
from app.contracts.registry import MODELS, TEXT_PROTOCOLS

WINDOWS_CMD_HEADER = (
    "@echo off\r\n"
    "setlocal DisableDelayedExpansion\r\n"
    "set \"_NEURONYCH_SETUP_FILE=%~f0\"\r\n"
    "powershell.exe -NoProfile -Command \"$raw=Get-Content -Raw -LiteralPath $env:_NEURONYCH_SETUP_FILE; "
    "$body=($raw -split '(?m)^# POWERSHELL-SOURCE\\r?$',2)[1]; "
    "& ([scriptblock]::Create($body))\"\r\n"
    "if errorlevel 1 pause\r\n"
    "exit /b\r\n"
    "# POWERSHELL-SOURCE\r\n"
)


AGENT_SOURCES = {
    "claude-code": "https://code.claude.com/docs/en/llm-gateway",
    "codex": "https://developers.openai.com/codex/config-reference",
    "cline": "https://docs.cline.bot/provider-config/other-30-plus-providers",
    "continue": "https://docs.continue.dev/customize/model-providers/top-level/openai",
    "copilot": "https://code.visualstudio.com/docs/agent-customization/model-providers",
    "openclaw": "https://docs.openclaw.ai/concepts/model-providers/custom-providers",
    "hermes": "https://hermesagent.com/docs/reference/cli-commands",
    "opencode": "https://opencode.ai/docs/providers/",
    "zcode": "https://zcode.z.ai/en/docs/configuration",
    "jetbrains": "https://www.jetbrains.com/help/ai-assistant/bring-your-own-key-byok.html",
    "grok": "https://docs.grok.com/build/settings/reference",
    "gemini": "https://geminicli.com/docs/reference/configuration/",
    "antigravity": "https://antigravity.google/docs/models/",
    "cursor": "https://cursor.com/docs/settings/api-keys",
    "claude-desktop": "https://claude.com/docs/third-party/claude-desktop/gateway",
}


def available_agent_models(slugs, protocol):
    # Prefer the model's canonical native endpoint; do not infer that a Claude,
    # GPT, or Gemini model implements every wire format merely from its name.
    return sorted(
        slug for slug in slugs
        if slug in MODELS
        and MODELS[slug]["category"] == "chat"
        and MODELS[slug]["endpoint"] == "/v1/" + protocol
        and (
            not MODELS[slug].get("allowed_protocols")
            or protocol in MODELS[slug]["allowed_protocols"]
        )
    )


def render_agent_guides(base_url, lang, public_slugs, *, in_cabinet=False):
    def t(ru, en):
        return ru if lang == "ru" else en

    base = base_url.rstrip("/") + "/agents"
    v1 = base + "/v1"
    by_protocol = {protocol: available_agent_models(public_slugs, protocol) for protocol in sorted(TEXT_PROTOCOLS)}
    cards = []
    counter = 0

    def copy(label, template, protocol=None, filename=None):
        nonlocal counter
        if protocol and not by_protocol[protocol]:
            return ""
        counter += 1
        identifier = f"agent-copy-{counter}"
        attributes = ""
        if protocol:
            attributes = (
                f' data-agent-protocol="{escape(protocol)}" data-agent-template="{escape(template, quote=True)}"'
            )
            template = template.replace("__MODEL__", by_protocol[protocol][0])
        prefix = (
            f' data-agent-download-prefix="{escape(WINDOWS_CMD_HEADER, quote=True)}"'
            if filename and filename.endswith(".cmd") else ""
        )
        download = (
            f' <button class="copy-button" type="button" data-agent-download-target="{identifier}" '
            f'data-agent-filename="{escape(filename, quote=True)}"{prefix}>{t("Скачать", "Download")}</button>'
            if filename else ""
        )
        return (
            '<div class="agent-copy"><div class="agent-copy-head">'
            f'<strong>{escape(label)}</strong><button class="copy-button" type="button" '
            f'data-copy-target="{identifier}">{t("Копировать", "Copy")}</button>{download}</div>'
            f'<pre><code id="{identifier}"{attributes}>{escape(template)}</code></pre></div>'
        )

    def p(ru, en):
        return "<p>" + escape(t(ru, en)) + "</p>"

    def card(identifier, name, subtitle, protocol, content, source=None):
        source_url = AGENT_SOURCES.get(source or identifier)
        if protocol and not by_protocol[protocol]:
            content = p("Сейчас нет публичной модели для этого протокола. Проверьте каталог позже.",
                        "No public model for this protocol is currently available. Check the catalog later.")
        if source_url:
            content += (
                f'<p><a href="{escape(source_url, quote=True)}" rel="external noopener noreferrer">'
                + t("Официальная инструкция клиента", "Official client documentation") + "</a></p>"
            )
        cards.append(
            f'<details class="agent-card" id="agent-{identifier}"><summary><strong>{escape(name)}</strong>'
            f'<span>{escape(subtitle)}</span></summary><div class="agent-card-body">{content}</div></details>'
        )

    def fields(protocol="chat/completions", endpoint=None):
        return (
            copy("Base URL" if endpoint is None else "Endpoint", endpoint or v1)
            + copy("Model ID", "__MODEL__", protocol)
            + p("API Key: вставьте свой ключ Нейроныча в самом приложении.",
                "API Key: paste your Neuronych key directly into the application.")
        )

    def command_blocks(win, unix, protocol):
        return (
            p("Откройте новый PowerShell на Windows или Bash на macOS/Linux. Скопируйте нужную команду "
              "целиком, вставьте в терминал и нажмите Enter. Введите ключ при запросе (символы скрыты).",
              "Open a new PowerShell on Windows or Bash on macOS/Linux. Copy the complete command, "
              "paste it into the terminal and press Enter. Enter your key when prompted (input is hidden).")
            + copy("Windows · PowerShell", win, protocol)
            + copy("macOS / Linux · Bash", unix, protocol)
        )

    get_key_win = (
        '$env:NEURONYCH_API_KEY = [System.Net.NetworkCredential]::new("", '
        '(Read-Host "API key" -AsSecureString)).Password'
    )
    get_key_sh = 'read -rsp "API key: " NEURONYCH_API_KEY; printf "\\n"; export NEURONYCH_API_KEY'
    # Setup is local; neither the snippets nor the documentation page receive a key.
    claude_win = claude_windows_setup(base)
    claude_sh = claude_unix_setup(base)
    claude_steps = p(
        "Один раз скопируйте команду для своей ОС: она установит Claude Code при необходимости, "
        "сохранит настройки и запустит приложение. Введите ключ только один раз. "
        "Далее запускайте Claude Code как обычно. Для Windows можно скачать и открыть CMD-файл. "
        "Windows хранит ключ с DPAPI; "
        "macOS/Linux — в локальном файле с правами 0600 (не зашифрован), нужен Python 3.",
        "Copy the setup command once. It installs Claude Code if needed, saves your configuration "
        "and launches it. Enter the key once, then reopen Claude Code normally. "
        "On Windows you can download and open the CMD file. Windows uses DPAPI; "
        "macOS/Linux use a local 0600 file (not encrypted) and require Python 3.")
    card("claude-code", "Claude Code", "Windows · macOS · Linux", "messages",
         claude_steps + copy("Windows · PowerShell", claude_win, "messages", "neuronych-claude.cmd")
         + copy("macOS / Linux · Bash", claude_sh, "messages", "neuronych-claude.sh"))
    card("claude-vscode", "Claude Code в VS Code" if lang == "ru" else "Claude Code in VS Code",
         "VS Code · Terminal", "messages",
         p("Откройте встроенный терминал VS Code (Terminal → New Terminal) и выполните команду. "
           "Это запуск CLI внутри редактора, не настройка отдельного расширения.",
           "Open VS Code's integrated terminal (Terminal → New Terminal) and run the command. "
           "This launches the CLI in the editor, not a separate extension.")
         + command_blocks(claude_win, claude_sh, "messages"), "claude-code")

    codex_overrides = [
        "model_provider=neuronych", 'model_providers.neuronych.name="Neuronych"',
        f'model_providers.neuronych.base_url="{v1}"',
        'model_providers.neuronych.env_key="NEURONYCH_API_KEY"',
        'model_providers.neuronych.wire_api="responses"',
        "model_providers.neuronych.request_max_retries=0",
        "model_providers.neuronych.stream_max_retries=0",
        "model_providers.neuronych.supports_websockets=false",
    ]
    codex_cmd = 'codex -m "__MODEL__" ' + " ".join(f"-c '{item}'" for item in codex_overrides)
    codex_steps = p("Установите Codex CLI, затем откройте папку проекта. Команда задаёт провайдера "
                    "только для этого запуска; повторите её после выхода. Это не подписка ChatGPT.",
                    "Install Codex CLI, then open your project folder. This command selects the provider "
                    "for this launch only; repeat it after exit. It is not a ChatGPT subscription.")
    card("codex", "Codex / GPT", "Windows · macOS · Linux", "responses",
         codex_steps + command_blocks(get_key_win + "\n" + codex_cmd, "(\n" + get_key_sh + "\n" + codex_cmd + "\n)",
                                     "responses"))
    card("codex-vscode", "Codex в VS Code" if lang == "ru" else "Codex in VS Code", "VS Code · Terminal",
         "responses",
         p("Откройте Terminal → New Terminal в VS Code. Команда запускает Codex CLI в редакторе.",
           "Open Terminal → New Terminal in VS Code. The command launches the Codex CLI in the editor.")
         + command_blocks(get_key_win + "\n" + codex_cmd,
                          "(\n" + get_key_sh + "\n" + codex_cmd + "\n)", "responses"), "codex")
    card("codex-app", "Codex App", t("Настольное приложение", "Desktop app"), None,
         p("Подключение CLI не настраивает автоматически настольный клиент или облачные задачи. "
           "Для стороннего API используйте Codex CLI выше; поддержка десктопного режима отдельно не подтверждена.",
           "CLI configuration does not automatically configure desktop or cloud tasks. "
           "Use Codex CLI above for a custom API; desktop-mode support is not verified separately."), "codex")
    card("chatgpt", "ChatGPT", "Web · Windows · macOS · iOS · Android", None,
         p("В обычном приложении ChatGPT нельзя переключить провайдера модели на наш API. "
           "Чтобы использовать GPT через Нейроныча, выберите Codex, Cline или Python SDK.",
           "The ordinary ChatGPT app does not expose a custom model provider endpoint. "
           "To use GPT through Neuronych, choose Codex, Cline or the Python SDK."))

    card("cline", "VS Code · Cline", "Windows · macOS · Linux", "chat/completions",
         p("Установите Cline в Extensions. Откройте Cline → Settings → API Provider → OpenAI Compatible. "
           "Скопируйте поля, сохраните настройки и отправьте «Ответь OK».",
           "Install Cline from Extensions. Open Cline → Settings → API Provider → OpenAI Compatible. "
           "Copy these fields, save, then send “Reply OK.”") + fields())
    card("vscode", "VS Code · Continue", "Windows · macOS · Linux", "chat/completions",
         p("Установите Continue. Откройте настройки локального агента config.yaml, добавьте модель в models; "
           "не удаляйте существующие настройки. Замените KEY только в локальном файле.",
           "Install Continue. Open its local config.yaml, add the model under models, preserving existing "
           "settings. Replace KEY only in your local file.")
         + copy("config.yaml", f'  - name: Neuronych\n    provider: openai\n    model: __MODEL__\n'
                f'    apiBase: "{v1}"\n    apiKey: KEY', "chat/completions"), "continue")
    card("copilot", "GitHub Copilot", "VS Code · BYOK", "chat/completions",
         p("Откройте Command Palette → Manage Language Models → Add Model → Custom Endpoint. "
           "Выберите Chat Completions, если доступно; в старой версии используйте OpenAI Compatible "
           "с Base URL. Выберите добавленную модель в чате. BYOK не заменяет GitHub для автодополнения. "
           "Доступность зависит от версии VS Code и политики организации.",
           "Open Command Palette → Manage Language Models → Add Model → Custom Endpoint. "
           "Choose Chat Completions if available; older versions use OpenAI Compatible with Base URL. "
           "Select the added model in chat. BYOK does not replace GitHub for inline completions. "
           "Availability depends on VS Code version and organization policy.")
         + fields(endpoint=v1 + "/chat/completions") + copy("Base URL", v1))
    openclaw_protocols = (
        ("messages", "anthropic", "neuronych-claude", "Claude · Anthropic Messages"),
        ("responses", "openai-responses", "neuronych-gpt", "GPT · OpenAI Responses"),
        ("chat/completions", "openai", "neuronych-chat", "OpenAI Chat Completions"),
    )
    openclaw_content = p(
        "Откройте терминал с установленным OpenClaw. Выберите семейство моделей ниже, затем "
        "скопируйте команду мастера настройки. Введите ключ при запросе. Если мастер откроет "
        "ручной выбор, выберите Custom Provider и укажите соответствующий протокол и поля.",
        "With OpenClaw installed, choose a model family below and copy the setup wizard command. "
        "Enter the key when prompted. If the wizard requires manual selection, choose Custom Provider "
        "and enter the matching protocol and fields.",
    )
    for protocol, compatibility, provider_id, label in openclaw_protocols:
        if not by_protocol[protocol]:
            continue
        openclaw_content += (
            f"<h3>{escape(label)}</h3>"
            + copy(
                "Terminal",
                f'openclaw onboard --auth-choice custom-api-key --custom-base-url "{v1}" '
                f'--custom-model-id "__MODEL__" --custom-provider-id {provider_id} '
                f'--custom-compatibility {compatibility}',
                protocol,
            )
            + copy("Provider ID", provider_id)
            + fields(protocol)
            + copy(
                t("Проверить подключение", "Test connection"),
                f'openclaw infer model run --local --model "{provider_id}/__MODEL__" --prompt "Reply OK"',
                protocol,
            )
        )
    if by_protocol["messages"]:
        # A standalone first request, without modifying an existing OpenClaw profile or starting a gateway.
        smoke_config = json.dumps({
            "models": {"mode": "merge", "providers": {"neuronych-claude": {
                "baseUrl": v1, "apiKey": "$" + "{NEURONYCH_API_KEY}", "api": "anthropic-messages",
                "models": [{"id": "__MODEL__", "name": "__MODEL__"}],
            }}},
            "agents": {"defaults": {"model": {"primary": "neuronych-claude/__MODEL__"}, "workspace": ""}},
            "gateway": {"mode": "local"},
        }, indent=2)
        smoke_test = 'openclaw infer model run --local --model "neuronych-claude/__MODEL__" --prompt "Reply OK"'
        smoke_win = (
            '& {\n'
            '  $oldState = $env:OPENCLAW_STATE_DIR; $oldConfig = $env:OPENCLAW_CONFIG_PATH\n'
            '  $oldKey = $env:NEURONYCH_API_KEY\n'
            '  try {\n'
            '    $root = Join-Path ([IO.Path]::GetTempPath()) ("neuronych-openclaw-" + [guid]::NewGuid())\n'
            '    [IO.Directory]::CreateDirectory($root) | Out-Null\n'
            '    $env:OPENCLAW_STATE_DIR = $root; $env:OPENCLAW_CONFIG_PATH = Join-Path $root "openclaw.json"\n'
            f'    {get_key_win}\n'
            "    $config = @'\n" + smoke_config + "\n'@ | ConvertFrom-Json\n"
            '    $config.agents.defaults.workspace = $root\n'
            '    [IO.File]::WriteAllText($env:OPENCLAW_CONFIG_PATH, ($config | ConvertTo-Json -Depth 20), '
            '[Text.UTF8Encoding]::new($false))\n'
            f'    {smoke_test}\n'
            '  } finally {\n'
            '    $env:OPENCLAW_STATE_DIR = $oldState; $env:OPENCLAW_CONFIG_PATH = $oldConfig\n'
            '    $env:NEURONYCH_API_KEY = $oldKey\n'
            '  }\n'
            '}'
        )
        smoke_unix = (
            '(\n' + get_key_sh + '\n'
            '  export OPENCLAW_STATE_DIR="$(mktemp -d)"\n'
            '  export OPENCLAW_CONFIG_PATH="$OPENCLAW_STATE_DIR/openclaw.json"\n'
            "  node -e 'const fs=require(\"fs\"); const c=JSON.parse(fs.readFileSync(0,\"utf8\")); "
            'c.agents.defaults.workspace=process.env.OPENCLAW_STATE_DIR; '
            'fs.writeFileSync(process.env.OPENCLAW_CONFIG_PATH,JSON.stringify(c));'
            "' <<'JSON'\n" + smoke_config + '\nJSON\n'
            + '  ' + smoke_test + '\n)'
        )
        openclaw_content += (
            f'<h3>{t("Быстрый тест Claude без настройки OpenClaw", "Quick Claude test without setup")}</h3>'
            + p(
                "Уже установлен OpenClaw? Скопируйте команду для своей ОС и введите API-ключ. "
                "Будет один платный запрос к Claude в отдельной временной конфигурации, без изменения "
                "основного профиля и запуска шлюза OpenClaw.",
                "Already have OpenClaw? Copy the command for your OS and enter your API key. "
                "It makes one billed Claude request with an isolated temporary configuration, without "
                "changing your main profile or starting the OpenClaw gateway.",
            )
            + command_blocks(smoke_win, smoke_unix, "messages")
        )
    if not any(by_protocol.values()):
        openclaw_content = p(
            "Сейчас нет публичных моделей для OpenClaw. Проверьте каталог позже.",
            "No public models for OpenClaw are currently available. Check the catalog later.",
        )
    else:
        openclaw_content += p(
            "Команда проверки делает один платный запрос к выбранной модели. Для уже настроенного "
            "OpenClaw можно добавить отдельного Custom Provider, не сбрасывая текущую конфигурацию.",
            "The test command makes one billed request to the selected model. In an existing OpenClaw "
            "installation you can add a separate Custom Provider without resetting current settings.",
        )
    card("openclaw", "OpenClaw", "Claude · GPT · Chat / Windows · macOS · Linux", None, openclaw_content)
    card("hermes", "Hermes Agent", "Windows / WSL · macOS · Linux", "chat/completions",
         p("Выйдите из текущей сессии Hermes, откройте терминал и выполните команду. "
           "Выберите Custom endpoint (OpenAI-compatible), введите URL, ключ и ID модели. Запустите hermes.",
           "Exit the current Hermes session, open a terminal and run the command. "
           "Choose Custom endpoint (OpenAI-compatible), enter URL, key and model ID. Start hermes.")
         + copy("Terminal", "hermes model") + fields())
    opencode = json.dumps({
        "$schema": "https://opencode.ai/config.json",
        "providers": {"neuronych": {
            "name": "Neuronych", "env": ["NEURONYCH_API_KEY"],
            "package": "@opencode/ai/providers/openai-compatible",
            "settings": {"baseURL": v1},
            "models": {"__MODEL__": {"name": "__MODEL__"}},
        }},
        "model": "neuronych/__MODEL__",
    }, indent=2)
    card("opencode", "OpenCode", "V2 · Windows · macOS · Linux", "chat/completions",
         p("В папке проекта откройте opencode.json. Добавьте настройки в существующий JSON "
           "(если файла нет, создайте его). В новом терминале введите ключ и запустите OpenCode.",
           "Open opencode.json in your project folder. Merge these settings into the existing JSON "
           "(create the file if absent). In a new terminal enter your key and start OpenCode.")
         + copy("opencode.json", opencode, "chat/completions")
         + command_blocks(get_key_win + "\nopencode", "(\n" + get_key_sh + "\nopencode\n)", "chat/completions"))
    card("zcode", "ZCode", "Windows · macOS · Linux", "chat/completions",
         p("В Model Settings нажмите Add provider → Create custom provider. Имя Neuronych, "
           "формат Chat Completions. Вставьте поля, включите модель и нажмите Test model.",
           "In Model Settings select Add provider → Create custom provider. Name it Neuronych, "
           "choose Chat Completions, paste fields, enable the model and select Test model.") + fields())
    card("jetbrains", "JetBrains · AI Assistant / Junie", "IntelliJ IDEA · PyCharm · WebStorm", "chat/completions",
         p("Settings → Tools → AI Assistant → Providers & API keys → OpenAI-compatible. "
           "Заполните URL и ключ, проверьте соединение и выберите доступную модель. "
           "Поддержка отдельных функций Junie зависит от версии и настроек IDE.",
           "Settings → Tools → AI Assistant → Providers & API keys → OpenAI-compatible. "
           "Fill in URL and key, test the connection and select an available model. "
           "Junie feature availability depends on IDE version and configuration.") + fields())
    grok_config = (
        '[model.neuronych]\nname = "Neuronych"\nmodel = "__MODEL__"\n'
        f'base_url = "{v1}"\nenv_key = "NEURONYCH_API_KEY"\napi_backend = "chat_completions"\n'
    )
    card("grok", "Grok Build", "Terminal UI", "chat/completions",
         p("Добавьте блок в пользовательский ~/.grok/config.toml, не заменяя существующие настройки. "
           "В новом терминале введите ключ и запустите grok с этой моделью. Авторизация Grok "
           "для других функций не заменяется.",
           "Add the block to your user ~/.grok/config.toml without replacing existing settings. "
           "In a new terminal enter the key and launch grok with this model. Grok authentication for other "
           "features remains separate.")
         + copy("config.toml", grok_config, "chat/completions")
         + command_blocks(get_key_win + "\ngrok -m neuronych",
                          "(\n" + get_key_sh + "\ngrok -m neuronych\n)", "chat/completions"))
    card("cursor", "Cursor", t("Проверить версию клиента", "Check client version"), None,
         p("Если в вашей версии есть OpenAI API Key и Override OpenAI Base URL, используйте режим Chat Completions "
           "и модель из соответствующего списка выше. Поддержка агента, встроенных инструментов "
           "и автодополнения не подтверждена. Если полей нет, используйте Cline.",
           "If your version exposes OpenAI API Key and Override OpenAI Base URL, use Chat Completions and "
           "a model from the matching list above. Agent, bundled tools and completion support are not verified. "
           "If those fields are unavailable, use Cline.") + fields())
    card("claude-desktop", "Claude Desktop / Claude App", "Windows · macOS · Linux", "messages",
         p("Не вводите ключ Нейроныча на обычном экране входа Claude API. "
           "В меню приложения выберите Help → Troubleshooting → Enable Developer Mode, "
           "затем Developer → Configure Third-Party Inference. Выберите Import configuration "
           "и импортируйте JSON-профиль ниже (сохраните его как neuronych.json). "
           "В Connection указан Gateway и Static API key: введите ключ только там, "
           "нажмите Test connection, Apply Changes и Save & Restart. "
           "После сохранения повторный ввод ключа не нужен; совместимость Desktop ещё проверяется.",
           "Do not enter your Neuronych key on the normal Claude API sign-in screen. "
           "Open Help → Troubleshooting → Enable Developer Mode, then Developer → Configure Third-Party Inference. "
           "Choose Import configuration and import this JSON profile (save it as neuronych.json). "
           "In Connection, Gateway and Static API key are preselected: enter the key there, "
           "then Test connection, Apply Changes and Save & Restart. The app saves the key; "
           "Desktop compatibility is still being verified.")
         + copy("neuronych.json", claude_desktop_profile(base), "messages", "neuronych.json"))
    card("gemini", "Gemini CLI", t("Требуется адаптер Gemini", "Gemini adapter required"), None,
         p("Gemini CLI ожидает нативный Google API и его собственные пути. Текущий контракт Нейроныча "
           "не совпадает с ними. Не вставляйте ключ в Google login; используйте совместимый чат-клиент.",
           "Gemini CLI expects the native Google API and its paths. The current Neuronych contract does not "
           "match them. Do not paste the key into Google login; use a compatible chat client."))
    card("antigravity", "Antigravity", t("Требуется enterprise gateway", "Enterprise gateway required"), None,
         p("Потребительское приложение не позволяет задать произвольный URL для BYOK. "
           "Корпоративный шлюз требует отдельной настройки и проверки; пока используйте Cline.",
           "The consumer app does not support a custom BYOK URL. An enterprise gateway requires separate "
           "setup and verification; use Cline for now."))

    python = (
        'from getpass import getpass\nfrom uuid import uuid4\nfrom openai import OpenAI\n\n'
        f'client = OpenAI(base_url="{base_url.rstrip("/")}/v1", api_key=getpass("API key: "), max_retries=0)\n'
        'response = client.chat.completions.create(\n    model="__MODEL__",\n'
        '    messages=[{"role": "user", "content": "Reply OK"}],\n'
        '    extra_headers={"Idempotency-Key": str(uuid4())},\n)\nprint(response.choices[0].message.content)\n'
    )
    card("python", "Python SDK", "Windows · macOS · Linux", "chat/completions",
         p("Установите Python, выполните python -m pip install openai. Сохраните код как test_api.py, "
           "запустите python test_api.py. Ключ вводится в терминале; запрос платный.",
           "Install Python, run python -m pip install openai. Save the code as test_api.py, run "
           "python test_api.py. Enter the key in the terminal; the request is billed.")
         + copy("Python", python, "chat/completions"))
    js = (
        'import OpenAI from "openai";\nimport { randomUUID } from "node:crypto";\n'
        'const key = process.env.NEURONYCH_API_KEY;\nif (!key) throw new Error("Set NEURONYCH_API_KEY");\n'
        f'const client = new OpenAI({{ baseURL: "{base_url.rstrip("/")}/v1", apiKey: key, maxRetries: 0 }});\n'
        'const answer = await client.chat.completions.create({ model: "__MODEL__",\n'
        '  messages: [{ role: "user", content: "Reply OK" }] },\n'
        '  { headers: { "Idempotency-Key": randomUUID() } });\nconsole.log(answer.choices[0].message.content);\n'
    )
    card("javascript", "JavaScript SDK", "Node.js · Windows · macOS · Linux", "chat/completions",
         p("В своей папке выполните npm install openai. Сохраните код в test.mjs. Не помещайте ключ "
           "в браузер. Скопируйте команду для своей ОС, чтобы запустить файл.",
           "In your folder run npm install openai. Save the code in test.mjs. Never put the key in the browser. "
           "Copy the command for your OS to run it.")
         + copy("test.mjs", js, "chat/completions")
         + command_blocks(get_key_win + "\nnode test.mjs", "(\n" + get_key_sh + "\nnode test.mjs\n)",
                          "chat/completions"))
    card("curl", "SDK / curl", "Windows · macOS · Linux", "chat/completions",
         p("Начните с бесплатного запроса списка моделей. В платных вызовах используйте основной API "
           "и уникальный Idempotency-Key на каждую операцию.",
           "Start with a free model-list request. For billed calls use the main API and a unique "
           "Idempotency-Key per operation.")
         + copy("Windows · PowerShell", f'curl.exe "{base_url.rstrip("/")}/v1/models"')
         + copy("macOS / Linux", f'curl "{base_url.rstrip("/")}/v1/models"'))

    selectors = ""
    labels = {"messages": "Claude · Messages", "responses": "GPT · Responses", "chat/completions": "Chat Completions"}
    for protocol, values in by_protocol.items():
        if values:
            options = "".join(f'<option value="{escape(slug)}">{escape(slug)}</option>' for slug in values)
            selectors += (f'<label>{labels[protocol]}<select data-agent-model="{protocol}">{options}</select></label>')
    key_url = base_url.rstrip("/") + "/cabinet"
    if in_cabinet:
        key_url += "?section=keys" + ("&lang=en" if lang == "en" else "")
    return (
        '<section class="agent-guides" aria-labelledby="agents"><h2 id="agents">'
        + t("Подключить AI-агента", "Connect an AI agent") + "</h2>"
        + p("1. Создайте API-ключ в кабинете и пополните баланс. 2. Выберите модель и приложение. "
            "3. Скопируйте команду для своей ОС или поля настройки. Ключ вводите только в своём приложении.",
            "1. Create an API key in your account and add funds. 2. Choose a model and app. "
            "3. Copy the command for your OS or setup fields. Enter the key only in your own application.")
        + f'<p><a class="button" href="{escape(key_url, quote=True)}">'
        + (t("Создать API-ключ", "Create API key") if in_cabinet
           else t("Открыть кабинет и создать ключ", "Open account and create a key")) + "</a></p>"
        + p("Маршрут /agents/v1 предназначен для клиентов без Idempotency-Key. Каждый новый запрос без "
            "этого заголовка — отдельная платная операция; не повторяйте запрос с неизвестным результатом. "
            "Функции конкретного клиента зависят от модели и версии, полный сквозной тест не заявляется.",
            "The /agents/v1 route is for clients without Idempotency-Key. Each new request without that header "
            "is a separate billed operation; do not retry an unknown result. Individual client features depend "
            "on model and version; full end-to-end testing is not claimed.")
        + '<div class="agent-model-selectors">' + selectors + '</div><div class="agent-grid">'
        + "".join(cards) + "</div>"
        + p("401 — проверьте ключ; 402 — баланс; 422 — протокол и ID модели; 409 — не повторяйте "
            "неизвестную операцию автоматически. Подробнее в разделе «Ошибки».",
            "401 — check key; 402 — balance; 422 — check protocol and model ID; 409 — do not retry an unknown "
            "operation automatically. See Errors for details.")
        + "</section>"
    )
