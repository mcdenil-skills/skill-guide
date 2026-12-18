"""Запрашиваем только явно выбранные пользователем публичные репозитории."""

import json
import re
import urllib.request
from urllib.error import HTTPError


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def github(path):
    with urllib.request.build_opener(NoRedirect).open(
        "https://api.github.com/repos/" + path, timeout=10
    ) as response:
        return json.load(response)


def version(value):
    if re.fullmatch(r"v?\d+(?:\.\d+){0,3}", value):
        parts = tuple(map(int, value.lstrip("v").split(".")))
        return parts + (0,) * (4 - len(parts))
    return None


def check(sources, fetch=github):
    results = {}
    for name, item in sources.items():
        repo = item["repo"]
        current = item["installed"]
        if not re.fullmatch(r"[a-zA-Z0-9][\w-]*/[a-zA-Z0-9][\w.-]*", repo, re.ASCII):
            raise ValueError("Ожидается owner/repository")
        status = "не проверено"
        latest = ""
        try:
            try:
                latest = fetch(repo + "/releases/latest")["tag_name"]
                a, b = version(current), version(latest)
                if a and b:
                    status = (
                        "устарело"
                        if a < b
                        else "совпадает"
                        if a == b
                        else "локальная новее"
                    )
                else:
                    status = "совпадает" if current == latest else "сверить тег"
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                latest = fetch(repo + "/commits?per_page=1")[0]["sha"]
                status = "совпадает" if latest == current else "сверить SHA"
        except (OSError, LookupError, ValueError, TypeError):
            status = "нет ответа"
        results[name] = dict(repo=repo, installed=current, latest=latest, status=status)
    return results
