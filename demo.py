"""Сборка демо без доступа к профилям."""

from guide import ROOT, html


def demo():
    rows = []
    signals = []
    for name, desc, client, hits in [
        (
            "moon-brief",
            "Собирает прогноз для лунной экспедиции из заметок экипажа.",
            "both",
            18,
        ),
        (
            "orbit-map",
            "Рисует карту пересадок между орбитальными станциями.",
            "codex",
            7,
        ),
        (
            "crater-check",
            "Ищет противоречия в названиях кратеров перед печатью атласа.",
            "claude",
            0,
        ),
        (
            "star-list",
            "Сравнивает списки звёзд и отмечает расхождения в координатах.",
            "codex",
            3,
        ),
        (
            "comet-letter",
            "Превращает дневник полёта в короткое письмо домой.",
            "claude",
            1,
        ),
        (
            "dust-index",
            "Раскладывает образцы по цвету, массе и месту сбора.",
            "codex",
            0,
        ),
    ]:
        for app in ["codex", "claude"] if client == "both" else [client]:
            rows.append(
                dict(
                    name=name,
                    desc=desc,
                    scope="Лунный атлас"
                    if name in ("crater-check", "star-list")
                    else "Глобально",
                    source="Кеш · Stardust" if name == "dust-index" else "Личные",
                    client=app,
                    cmd=name == "comet-letter",
                    digest=name,
                )
            )
        if hits:
            signals.append(
                dict(
                    client=app,
                    skill=name,
                    commands=hits,
                    days=min(hits, 4),
                    last="5 марта",
                )
            )
    return html(
        dict(
            rows=rows,
            projects=["Лунный атлас"],
            services=["MCP · moon-station · вкл.", "Плагин · Stardust · выкл."],
            usage=dict(signals=signals),
            rules=[dict(file="Лунный атлас · AGENTS.md", lines=24, imports=1)],
            repeated_rules=[],
            warnings=[],
            updates={
                "orbit-map": dict(
                    repo="fictional-moon/orbit-map",
                    installed="1.0",
                    latest="1.2",
                    status="устарело",
                )
            },
        ),
        True,
    )


if __name__ == "__main__":
    (ROOT / "demo/index.html").write_text(demo(), encoding="utf-8", newline="\n")
