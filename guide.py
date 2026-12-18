"""Skill-Guide. Обзор и частные снимки."""

import argparse
import datetime as dt
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from inventory import scan
from updates import check

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / "private"


def compare(old, new):
    def records(data):
        return {
            **{
                f"{r['scope']} · {r['client']} · {r['source']} · {r['name']} {r.get('origin', '')[:10]}": r[
                    "digest"
                ]
                for r in data["rows"]
            },
            **{r["file"]: r["digest"] for r in data["rules"]},
            **{s: "" for s in data["services"]},
        }

    before, after = records(old), records(new)
    return [
        f"{label} · {key}"
        for label, keys in [
            ("Добавлено", after.keys() - before.keys()),
            ("Исчезло", before.keys() - after.keys()),
            (
                "Изменено",
                {k for k in before.keys() & after.keys() if before[k] != after[k]},
            ),
        ]
        for key in sorted(keys)
    ]


def catalog(data):
    groups = defaultdict(list)
    for row in data["rows"]:
        groups[row["name"]].append(row)
    hits: Counter[str] = Counter()
    for signal in data.get("usage", {}).get("signals", []):
        hits[signal["skill"]] += signal["commands"]
    cards = []
    for name, rows in sorted(groups.items()):
        platforms = {r["client"] for r in rows}
        scopes = {r["scope"] for r in rows}
        sources = sorted({r["source"] for r in rows})
        project = "Глобально" not in scopes
        copies = len(
            {
                (
                    r["scope"],
                    r["source"],
                    r.get("origin", r["digest"]),
                    r["client"] if r["source"] != "Общие" else "",
                )
                for r in rows
            }
        )
        match = ""
        if copies > 1:
            match = (
                "Совпадает текст SKILL.md"
                if len({r["digest"] for r in rows}) == 1
                else "Есть разные версии текста"
            )
        update = data.get("updates", {}).get(name, {})
        cards.append(
            dict(
                name=name,
                platform="both" if len(platforms) > 1 else rows[0]["client"],
                source=" / ".join(sources),
                cat="project"
                if project
                else "plugin"
                if all(s.startswith("Кеш") for s in sources)
                else "global",
                desc=next(
                    (r["desc"] for r in rows if r["desc"]), "Описание отсутствует"
                ),
                when=", ".join(sorted(scopes)),
                cmd=any(r["cmd"] for r in rows),
                match=match,
                tags=["Только в проектах"] if project else [],
                uses=hits[name],
                core=bool(hits[name]),
                installed=update.get("installed", rows[0].get("version", "")),
                latest=update.get("latest", ""),
                updatable=update.get("status") == "устарело",
            )
        )
    return cards


def html(data, demo=False):
    cards = catalog(data)
    counts = Counter(c["platform"] for c in cards)
    counts["core"] = sum(c["core"] for c in cards)
    sections = {
        "Плагины, MCP и настройки": data["services"],
        "Инструкции": [
            f"{r['file']} · строк {r['lines']} · строк с @ {r['imports']}"
            for r in data["rules"]
        ]
        + ["Совпадают · " + ", ".join(group) for group in data["repeated_rules"]],
        "Повторы и варианты": [
            c["name"] + " · " + c["match"] for c in cards if c["match"]
        ],
        "Проверка версий": [
            f"{k} · {v['repo']} · {v['status']} · {v['installed']} → {v['latest']}"
            for k, v in data.get("updates", {}).items()
        ],
        "Изменения": data.get("changes", []),
        "Предупреждения": data["warnings"],
    }
    if "usage" in data:
        sections["Статистика"] = [
            f"{s['client']} · {s['skill']} · событий {s['commands']} · дней {s['days']} · {s['last']}"
            for s in data["usage"]["signals"]
        ]
    summary = (
        "Демо · все данные вымышлены" if demo else "Локальный обзор · " + data["date"]
    ) + f" · проектов {len(data['projects'])}"
    summary += (
        " · события за 90 дней" if "usage" in data else " · журналы не анализировались"
    )
    meta = dict(
        counts=counts,
        projects=len(data["projects"]),
        summary=summary,
        sections={k: v for k, v in sections.items() if v},
        categories=[
            dict(
                id="global",
                title="Глобальные навыки",
                emoji="✦",
                desc="включая общие команды",
            ),
            dict(
                id="project", title="В проектах", emoji="◇", desc="локальные дополнения"
            ),
            dict(
                id="plugin",
                title="Кеш плагинов",
                emoji="▤",
                desc="активность не подтверждена",
            ),
        ],
    )

    def js(value):
        return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")

    page = (ROOT / "template.html").read_text(encoding="utf-8")
    return page.replace(
        "/*CATALOG*/", f"window.SKILLS={js(cards)};window.SKILLS_META={js(meta)};"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project",
        action="append",
        default=[],
        type=Path,
        help="корень проекта, можно повторять",
    )
    parser.add_argument(
        "--projects-dir", type=Path, help="проверить непосредственные подпапки"
    )
    parser.add_argument(
        "--usage", action="store_true", help="учесть журналы за 90 дней"
    )
    parser.add_argument(
        "--updates", type=Path, help="JSON с подтверждёнными источниками GitHub"
    )
    parser.add_argument(
        "--save", action="store_true", help="создать приватный снимок и HTML"
    )
    args = parser.parse_args()
    projects = set(p.expanduser().resolve() for p in args.project)
    if args.projects_dir:
        projects.update(
            p.resolve()
            for p in args.projects_dir.expanduser().iterdir()
            if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
        )
    if any(not p.is_dir() or p == Path.home() for p in projects) or len(
        {p.name for p in projects}
    ) != len(projects):
        parser.error("Нужны существующие проекты с разными именами")
    data = scan(Path.home(), sorted(projects))
    now = dt.datetime.now().astimezone()
    data["date"] = now.isoformat()
    if args.usage:
        from usage import usage

        data["usage"] = usage()
        if data["usage"]["errors"]:
            data["warnings"].append(
                "Пропуски статистики " + str(data["usage"]["errors"])
            )
    if args.updates:
        data["updates"] = check(
            json.loads(args.updates.read_text(encoding="utf-8-sig"))
        )
    cards = catalog(data)
    print(
        "Имен",
        len(cards),
        "· повторов и вариантов",
        sum(bool(c["match"]) for c in cards),
        "· настроек",
        len(data["services"]),
        "· инструкций",
        len(data["rules"]),
        "· предупреждений",
        len(data["warnings"]),
    )
    if not args.save:
        print(
            json.dumps(
                {k: v for k, v in data.items() if k != "rows"}
                | {
                    "skills": [c["name"] for c in cards],
                    "copies": [c["name"] for c in cards if c["match"]],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    os.umask(0o077)
    if PRIVATE.is_symlink() or PRIVATE.resolve() != PRIVATE:
        parser.error("private не должна быть ссылкой")
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    for file in sorted(PRIVATE.glob("audit-*.json"), reverse=True):
        if file.is_symlink():
            continue
        try:
            old = json.loads(file.read_text(encoding="utf-8"))
            if old["projects"] == data["projects"]:
                data["changes"] = compare(old, data)
                data["previous"] = file.name
                break
        except (ValueError, TypeError, KeyError, OSError):
            data["warnings"].append("Снимок пропущен")
    stem = "audit-" + now.strftime("%Y%m%d-%H%M%S-%f")
    for ext, body in [
        (".html", html(data)),
        (".json", json.dumps(data, ensure_ascii=False, indent=2)),
    ]:
        with (PRIVATE / (stem + ext)).open("x", encoding="utf-8") as out:
            out.write(body)
        print("private/" + stem + ext)


if __name__ == "__main__":
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
