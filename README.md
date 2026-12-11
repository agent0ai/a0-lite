<p align="center">
  <img src="https://raw.githubusercontent.com/agent0ai/a0lite/main/assets/banner.svg" alt="Agent Zero Lite" width="100%">
</p>

<p align="center">
  <a href="https://agent-zero.ai"><img alt="Website" src="https://img.shields.io/badge/www-agent--zero.ai-0A192F?style=flat&amp;logo=googlechrome&amp;logoColor=white"></a>
  &nbsp;
  <a href="https://discord.gg/B8KZKNsPpj"><img alt="Discord" src="https://img.shields.io/badge/Discord-5865F2?style=flat&amp;logo=discord&amp;logoColor=white"></a>
  &nbsp;
  <a href="https://x.com/Agent0ai"><img alt="X" src="https://img.shields.io/badge/X-000000?style=flat&amp;logo=x&amp;logoColor=white"></a>
  &nbsp;
  <a href="https://www.youtube.com/@AgentZeroFW"><img alt="YouTube" src="https://img.shields.io/badge/YouTube-FF0000?style=flat&amp;logo=youtube&amp;logoColor=white"></a>
  &nbsp;
  <a href="https://github.com/sponsors/agent0ai"><img alt="GitHub Sponsors" src="https://img.shields.io/badge/Sponsors-FF69B4?style=flat&amp;logo=githubsponsors&amp;logoColor=white"></a>
</p>

# Agent Zero Lite - smaller than Pi, more extensible

<table>
  <tr>
    <td valign="top" width="60%">

> **Work in progress.**

The extension system, plugins and code execution of Agent Zero, rebuilt as the smallest agent we can make. Smaller than Pi.

- **One tool: the terminal.** Everything else is a `SKILL.md` or an `AGENTS.md`.
- **Zero bloat.** No MCP, no rules, no permission prompts, no dependencies.
- **Extensible all the way down.** Every relevant function is an extension point, and extensions extend each other.
- **Configurable on every level.** Global, per folder, per project. The closest one wins.
- **Zero telemetry.**

</td>
    <td valign="middle" align="center" width="40%"><img src="https://raw.githubusercontent.com/agent0ai/a0lite/main/assets/idle-ram.png" alt="Idle RAM: A0 Lite 27 MiB, Codex CLI 120 MiB, Claude Code 143 MiB, Pi Agent 118 MiB" width="100%"></td>
  </tr>
</table>

<p align="center">
  <img src="https://raw.githubusercontent.com/agent0ai/a0lite/main/assets/session.png" alt="A0 Lite building and checking a small site in the terminal" width="100%">
</p>

## Install

```sh
curl -LsSf https://a0lite.agent-zero.ai/install.sh | sh
```

Then run `a0` or `a0lite`.

Or from PyPI, with Python 3.12 or newer:

```sh
uv tool install a0lite
pip install a0lite
```

> [!NOTE]
> Plugins are not mutually compatible between Agent Zero and Agent Zero Lite. They are too different to unify in all areas.

## A0 Lite and Pi

<table>
  <tr>
    <th width="50%">A0 Lite</th>
    <th width="50%">Pi</th>
  </tr>
  <tr>
    <td valign="top"><h3>1 tool</h3><p>The terminal.</p></td>
    <td valign="top"><h3>4 tools</h3><p>Read, bash, edit, write.</p></td>
  </tr>
  <tr>
    <td valign="top"><h3>Every relevant function extensible</h3><p>168 functions that a few lines of Python can wrap, replace or run before and after, in the kernel, the extensions and every plugin.</p></td>
    <td valign="top"><h3>Hooks</h3><p>TypeScript extensions listen to a fixed list of 22 lifecycle events.</p></td>
  </tr>
  <tr>
    <td valign="top"><h3>6k lines of Python</h3><p>Runtime: 157 MB of Python and uv.</p><p><sub>The project's own code only, without dependencies and tests.</sub></p></td>
    <td valign="top"><h3>133k lines of TypeScript</h3><p>Runtime: 275 MB of Node.js and npm packages.</p><p><sub>The project's own code only, without dependencies and tests.</sub></p></td>
  </tr>
  <tr>
    <td valign="top"><h3>27 MiB of RAM</h3><p>Idle, waiting for your input.</p></td>
    <td valign="top"><h3>118 MiB of RAM</h3><p>Idle, waiting for your input.</p></td>
  </tr>
  <tr>
    <td valign="top"><h3>0 external dependencies</h3><p>Zero exposure to supply chain attacks, zero dependency conflicts.</p></td>
    <td valign="top"><h3>108 external dependencies</h3><p>npm packages installed with it, 17 of them direct.</p></td>
  </tr>
  <tr>
    <td valign="top"><h3>1,007 tokens</h3><p>Sent before your first word (system prompt, tools, skills...).</p></td>
    <td valign="top"><h3>1,557 tokens</h3><p>Sent before your first word (system prompt, tools, skills...).</p></td>
  </tr>
  <tr>
    <td valign="top"><h3>Up to 20% cheaper</h3><p>On longer tasks; 11% on average across all tasks. Up to 40% fewer tokens, mostly cached context.</p></td>
    <td valign="top"><h3>The baseline</h3><p>Pi 1.4.0.</p></td>
  </tr>
  <tr>
    <td valign="top"><h3>Aced 92% of tasks</h3><p>7 out of 211 runs touched files outside scope.</p></td>
    <td valign="top"><h3>Aced 84% of tasks</h3><p>20 out of 211 runs touched files outside scope.</p></td>
  </tr>
  <tr>
    <td valign="top"><p>The landing page A0 Lite built from one prompt.</p></td>
    <td valign="top"><p>The landing page Pi built from the same prompt.</p></td>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/agent0ai/a0lite/main/assets/landing-a0lite.png" alt="The landing page A0 Lite built" width="100%"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/agent0ai/a0lite/main/assets/landing-pi.png" alt="The landing page Pi built" width="100%"></td>
  </tr>
  <tr>
    <td valign="top"><h3>No MCP</h3><p>A skill and a shell command do the same job.</p></td>
    <td valign="top"><h3>MCP built in</h3><p>Servers, tool exposure and logins to configure.</p></td>
  </tr>
</table>

Estimates from our own benchmark: averages over 211 runs of each agent on the same 29 short tasks (bug fixes, features, scripts, repo chores), with DeepSeek V4.1 Flash, GPT-6 Luna, Claude Haiku 5.5, Claude Sonnet 5.5 and GLM 5.3 Flash. The token saving differs by model, from none on GLM to half on GPT-6 Luna. Tokens before the first word and the landing pages: `deepseek-v4-1-flash-1017`.

---

<p align="center">
  Made by <a href="https://agent-zero.ai">Agent Zero</a>
</p>
<p align="center">
  <a href="https://agent-zero.ai">Website</a> ·
  <a href="https://github.com/agent0ai">GitHub</a> ·
  <a href="https://discord.gg/B8KZKNsPpj">Discord</a> ·
  <a href="https://x.com/Agent0ai">X</a> ·
  <a href="https://www.youtube.com/@AgentZeroFW">YouTube</a> ·
  <a href="https://github.com/sponsors/agent0ai">Sponsor</a>
</p>
