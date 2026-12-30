# OMD Homebrew tap

Install the current public beta of OMD on macOS:

```bash
brew install omd-local/omd/omd
```

Then verify the command-line tools and backend capabilities:

```bash
omd --version
omd doctor
omd capabilities --json
omd-mcp < /dev/null
```

Use **OMD backend 0.3.0b7** from this tap with **OMD Home** in Obsidian.
Install the plugin separately using the guides below. Capture and optional
DeepSeek use the same backend; basic capture does not need AI:

- [中文安装与首次使用指南](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.md)
- [English installation and first-use guide](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.en.md)

Existing users can run `brew update`, then `brew upgrade omd-local/omd/omd`.
Confirm `omd --version` reports `0.3.0b7`. Compare the full `build_revision`
from `omd capabilities --json` with `source_revision` in
[`build-info.json` on the b7 Release](https://github.com/omd-local/markdown-everything/releases/tag/v0.3.0b7).
In Obsidian, return to **Settings > OMD Home > Capture and processing** and
run **Check again**. A custom **Advanced OMD paths** override can still select
an older installation; set it to the installed executable printed by
`echo "$(brew --prefix omd-local/omd/omd)/bin/omd"` if needed.

The plugin and backend are updated separately. Speech transcription, Ollama
models, and the Calendar helper are optional, separate setup steps described
in the guides; basic capture does not need AI.

The browser UI remains outside this core release. `omd-ui` explains its
unavailability and does not start a server. OMD Home, the CLI, and MCP do not
require that browser UI.

Project documentation and release notes live in
[`omd-local/markdown-everything`](https://github.com/omd-local/markdown-everything).
