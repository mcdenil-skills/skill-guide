"""Read only local usage metadata. Never export messages, tool arguments or tool output."""

import collections
import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path

H = Path.home()


def skill_names(command: str, home: str) -> set[str]:
    """Accept Windows, POSIX and JSON-escaped paths from local command logs."""

    def normalize(value):
        return re.sub(r"[\\/]+", "/", value)

    if command.startswith(('"', "{", "[")):
        try:
            decoded = json.loads(command)
            command = (
                decoded
                if isinstance(decoded, str)
                else json.dumps(decoded, ensure_ascii=False)
            )
        except ValueError:
            pass
    base = normalize(home).rstrip("/")
    if re.match(r"^[A-Za-z]:", base):
        base = "(?i:" + re.escape(base) + ")"
    else:
        base = re.escape(base)
    pattern = (
        r"(?:" + base + r"|~|\$HOME|\$env:USERPROFILE|%USERPROFILE%)"
        r"/\.(?:agents|codex|claude)/(?:plugins/cache|skills)/"
        r"([\w@./ -]+)/SKILL\.md\b"
    )
    return {path.rsplit("/", 1)[-1] for path in re.findall(pattern, normalize(command))}


READ = re.compile(
    r"\b(cat|head|tail|sed|readFileSync|readFile|read_text|open|less|awk|(?i:Get-Content))\b"
)


def usage(days=90):
    cutoff = (dt.date.today() - dt.timedelta(days=days - 1)).isoformat()
    errors: collections.Counter[str] = collections.Counter()
    coverage: collections.Counter[str] = collections.Counter()
    dates = set()
    events = set()

    def parse(fd, client):
        pending = {}
        for line in fd:
            if client == "Codex" and b"response_item" not in line[:180]:
                continue
            if client == "Codex" and b"call" not in line[:210]:
                continue
            try:
                o = json.loads(line)
                if not isinstance(o, dict):
                    continue
                if client == "Claude" and o.get("type") != "assistant":
                    continue
                day = (
                    dt.datetime.fromisoformat(o["timestamp"])
                    .astimezone()
                    .date()
                    .isoformat()
                )
            except (ValueError, TypeError, KeyError):
                errors["unparsed"] += 1
                continue
            if day < cutoff:
                continue
            dates.add((client, day))
            if client == "Claude":
                msg = o.get("message", {})
                if not isinstance(msg, dict) or not isinstance(
                    msg.get("content"), list
                ):
                    continue
                for a in msg["content"]:
                    if (
                        not isinstance(a, dict)
                        or a.get("type") != "tool_use"
                        or a.get("name") != "Skill"
                    ):
                        continue
                    if not isinstance(a.get("input"), dict):
                        continue
                    n = a["input"].get("skill", "")
                    if (
                        isinstance(n, str)
                        and isinstance(a.get("id"), str)
                        and re.fullmatch(r"[\w:-]{1,120}", n)
                    ):
                        events.add((client, n, day, a["id"]))
                continue
            p = o.get("payload", {})
            if not isinstance(p, dict):
                continue
            i = p.get("call_id")
            if not isinstance(i, str) or not i:
                continue
            if p.get("type") in ("function_call", "custom_tool_call") and p.get(
                "name"
            ) in ("exec", "exec_command", "shell_command", "shell", "js"):
                s = str(p.get("input", p.get("arguments", "")))
                if "SKILL.md" in s and READ.search(s):
                    hits = skill_names(s, str(H))
                    if hits:
                        pending[i] = (day, hits)
            elif i in pending and "output" in p:
                date, hits = pending.pop(i)
                s = str(p["output"]).replace("\\n", "\n")
                if re.search("No such file|exited with code [1-9]", s[:750]):
                    continue
                for n in re.findall(
                    r'(?m)^\s*(?:\d+\s+)?name:\s*["\x27]?([\w:.\-]+)', s
                ):
                    if n.split(":")[-1] in hits:
                        events.add((client, n, date, i))

    for root, cl in [
        (H / ".codex/sessions", "Codex"),
        (H / ".codex/archived_sessions", "Codex"),
        (H / ".claude/projects", "Claude"),
    ]:
        for f in root.rglob("*.jsonl*"):
            if not f.name.endswith((".jsonl", ".jsonl.zst")) or f.is_symlink():
                continue
            try:
                if dt.date.fromtimestamp(f.stat().st_mtime).isoformat() < cutoff:
                    continue
                if f.suffix == ".zst":
                    if not shutil.which("zstd"):
                        errors["no_zstd"] += 1
                        continue
                    with subprocess.Popen(
                        ["zstd", "-dcq", str(f)], stdout=-1, stderr=-3
                    ) as proc:
                        parse(proc.stdout, cl)
                        if proc.wait():
                            errors["zstd"] += 1
                            continue
                else:
                    with f.open("rb") as fd:
                        parse(fd, cl)
                coverage[cl] += 1
            except OSError:
                errors["file_error"] += 1
    counts = collections.defaultdict(list)
    for client, n, d, i in events:
        counts[client, n].append(d)
    return {
        "since": cutoff,
        "files": dict(coverage),
        "days": dict(collections.Counter(c for c, d in dates)),
        "errors": dict(errors),
        "signals": [
            dict(client=c, skill=n, commands=len(ds), days=len(set(ds)), last=max(ds))
            for (c, n), ds in sorted(counts.items(), key=lambda x: (-len(x[1]), x[0]))
        ],
    }


if __name__ == "__main__":
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(usage(), ensure_ascii=False, indent=2))
