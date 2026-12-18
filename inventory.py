"""Локальная инвентаризация. Никакого исполнения инструкций из профилей."""

import hashlib
import json
import re
import tomllib
from collections import defaultdict
from pathlib import Path


def mapping(value):
    return value if isinstance(value, dict) else {}


def scan(home: Path, projects: list[Path]):
    rows = []
    rules = []
    services = []
    warnings = []
    seen = set()
    hashes = defaultdict(list)

    def read(path):
        if not path.is_file():
            return ""
        try:
            return path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            warnings.append("Не удалось прочитать " + path.name)
            return ""

    def config(path):
        text = read(path)
        if not text:
            return {}
        try:
            result = tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)
            if isinstance(result, dict):
                return result
        except ValueError:
            pass
        warnings.append("Ошибка формата " + path.name)
        return {}

    def add(path, client, scope, source, cmd=False):
        if not path.is_file():
            return
        key = (scope, client, path.resolve())
        if key in seen:
            return
        seen.add(key)
        text = read(path)
        if not text:
            return
        header = text.split("\n---", 1)[0] if text.startswith("---") else ""

        def field(name):
            match = re.search(r"(?m)^" + name + r":[ \t]*(.*)$", header)
            return match[1].strip().strip("\"'") if match else ""

        name = field("name") or (path.stem if cmd else path.parent.name)
        rows.append(
            dict(
                name=name,
                origin=hashlib.sha256(str(path.resolve()).encode()).hexdigest(),
                client=client,
                scope=scope,
                source=source,
                desc=field("description")[:400],
                cmd=cmd or field("disable-model-invocation").lower() == "true",
                version=field("version"),
                digest=hashlib.sha256(text.encode()).hexdigest(),
            )
        )

    def folder(root, client, scope, source):
        if root.is_dir():
            for child in sorted(root.iterdir()):
                if child.name == ".system":
                    folder(child, client, scope, "Системные")
                elif not child.name.startswith("."):
                    add(child / "SKILL.md", client, scope, source)

    def commands(root, scope, source):
        for file in sorted(root.rglob("*.md")):
            add(file, "claude", scope, source, True)

    def inspect(data, scope, client):
        for key, kind in [
            ("plugins", "Плагин"),
            ("enabledPlugins", "Плагин"),
            ("mcp_servers", "MCP"),
            ("mcpServers", "MCP"),
        ]:
            for name, setting in mapping(data.get(key)).items():
                enabled = mapping(setting).get("enabled", setting is not False)
                services.append(
                    f"{scope} · {client} · {kind} · {name} · "
                    + ("вкл." if enabled else "выкл.")
                )
        for key in ("permissions", "hooks"):
            for name, group in mapping(data.get(key)).items():
                if isinstance(group, list):
                    services.append(f"{scope} · {client} · {key}/{name} · {len(group)}")

    user = config(home / ".claude.json")
    inspect(user, "Глобально", "Claude")
    registry = config(home / ".claude/plugins/installed_plugins.json")
    for name, entries in mapping(registry.get("plugins")).items():
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict):
                    project = entry.get("projectPath")
                    if project and project not in {str(p) for p in projects}:
                        continue
                    scope_name = Path(project).name if project else "Глобально"
                    version = entry.get("version")
                    if not isinstance(version, str) or not re.fullmatch(
                        r"[a-zA-Z0-9._+-]{1,60}", version
                    ):
                        version = "версия неизвестна"
                    services.append(
                        f"{scope_name} · Claude · установлен · {name} · {version}"
                    )
    for base in [home, *projects]:
        local = base != home
        scope = base.name if local else "Глобально"
        cod = base / ".codex"
        cla = base / ".claude"
        files = [cod / "AGENTS.md", cod / "AGENTS.override.md", cla / "CLAUDE.md"]
        if local:
            files += [
                base / n
                for n in (
                    "AGENTS.md",
                    "AGENTS.override.md",
                    "CLAUDE.md",
                    "CLAUDE.local.md",
                )
            ]
            inspect(config(base / ".mcp.json"), scope, "Claude")
            inspect(
                mapping(mapping(user.get("projects")).get(str(base))), scope, "Claude"
            )
        for path in files:
            text = read(path)
            if text:
                label = f"{scope} · {path.relative_to(base)}"
                digest = hashlib.sha256(text.encode()).hexdigest()
                hashes[digest].append(label)
                rules.append(
                    dict(
                        file=label,
                        lines=len(text.splitlines()),
                        imports=len(re.findall(r"(?m)^@", text)),
                        digest=digest,
                    )
                )
        inspect(config(cod / "config.toml"), scope, "Codex")
        inspect(config(cod / "hooks.json"), scope, "Codex")
        for file in ("settings.json", "settings.local.json"):
            inspect(config(cla / file), scope, "Claude")
        for client, root in [("codex", cod), ("claude", cla)]:
            folder(root / "skills", client, scope, "Личные" if not local else "Проект")
            if not local:
                for root_dir in sorted((root / "plugins/cache").glob("*/*/*")):
                    plugin = "Кеш · " + root_dir.parent.name + " " + root_dir.name
                    folder(root_dir / "skills", client, scope, plugin)
                    if client == "claude":
                        commands(root_dir / "commands", scope, plugin)
        for client in ("claude", "codex"):
            folder(base / ".agents/skills", client, scope, "Общие")
        commands(cla / "commands", scope, "Команды")
    return dict(
        rows=rows,
        rules=rules,
        services=services,
        warnings=warnings,
        repeated_rules=[v for v in hashes.values() if len(v) > 1],
        projects=[p.name for p in projects],
    )
