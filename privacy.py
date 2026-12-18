"""Проверка точного содержимого индекса и сборка ZIP из проверенных байтов."""

import argparse
import hashlib
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from demo import demo

FILES = set(
    """.gitattributes .gitignore .github/workflows/ci.yml LICENSE README.md CONTRIBUTING.md
guide.py inventory.py updates.py usage.py template.html demo.py demo/index.html
demo/preview.png test_guide.py privacy.py""".split()
)
BLOCK = re.compile(
    r"(?i)(?:/(?:Users|home|private|Volumes|var/folders|mnt)/|[a-z]:[\\/]Users[\\/]|file[:]/|ssh[:]//|git[@]|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:\d{1,3}\.){3}\d{1,3}\b|\b\w+\.(?:internal|local|lan)\b(?!\.(?:json|md))|-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:password|token|api_key)\s*[:=]\s*['\"]?\S{6,})"
)


def validate(files, markers=()):
    if set(files) != FILES:
        raise ValueError("Состав расходится с разрешённым списком")
    for name, body in files.items():
        if name == "demo/preview.png":
            if (
                hashlib.sha256(body).hexdigest()
                != "12314e65cfb633d257da62af40e3c61dd0263c8b0adda36e50e044ee1450c6d4"
            ):
                raise ValueError("Снимок экрана изменён")
            continue
        text = body.decode("utf-8")
        if BLOCK.search(text) or any(
            m.strip() and m.strip().casefold() in text.casefold() for m in markers
        ):
            raise ValueError("Закрытые данные в " + name)
        for link in re.findall(r'https?://[^\s"<>\x27)]+', text):
            if not link.startswith(
                (
                    "https://github.com/mcdenil-skills/skill-guide",
                    "https://api.github.com/repos/",
                    "https://github.com/gitleaks/gitleaks/",
                )
            ):
                raise ValueError("Проверьте ссылку в " + name)
    if files["demo/index.html"].decode().replace("\r\n", "\n") != demo():
        raise ValueError("Демо отличается от результата demo.py")


def index():
    def git(*args):
        return subprocess.check_output(["git", *args])

    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("Запустите из корня публичной копии")
    files = {}
    for entry in git("ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, oid, stage = meta.split()
        name = path.decode()
        if mode != b"100644" or stage != b"0" or name not in FILES:
            raise ValueError("Неожиданный файл, ссылка или конфликт в индексе")
        files[name] = git("cat-file", "blob", oid.decode())
        file = Path(name)
        if (
            file.is_symlink()
            or file.resolve() != Path.cwd() / file
            or file.read_bytes() != files[name]
        ):
            raise ValueError("Рабочая копия отличается от индекса " + name)
    return files


def check_history(markers):
    """Check all commits reachable from local refs before manual publication."""

    def git(*args):
        return subprocess.check_output(["git", *args])

    if git("rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Для аудита истории нужна полная копия")
    commits = git("rev-list", "--all").splitlines()
    if not commits:
        raise ValueError("Нет истории для проверки")
    noreply = re.compile(r"(?:[0-9]+\+)?[a-zA-Z0-9-]+@users[.]noreply[.]github[.]com")
    for sha in commits:
        raw = git("cat-file", "commit", sha.decode()).decode()
        header, _, message = raw.partition("\n\n")
        for field in ("author", "committer"):
            line = next(
                row for row in header.splitlines() if row.startswith(field + " ")
            )
            email = line.rsplit("<", 1)[1].split(">", 1)[0]
            if not noreply.fullmatch(email):
                raise ValueError("В истории обнаружена почта вне GitHub noreply")
        clean = noreply.sub("", raw)
        if BLOCK.search(clean) or any(
            m.strip() and m.strip().casefold() in clean.casefold() for m in markers
        ):
            raise ValueError("Проверьте метаданные коммита")
        for item in git("ls-tree", "-r", "-z", sha.decode()).split(b"\0"):
            if not item:
                continue
            meta, path = item.split(b"\t", 1)
            if not meta.startswith(b"100644 blob ") or path.decode() not in FILES:
                raise ValueError("Недопустимый путь в истории")
    subprocess.run(
        ["gitleaks", "git", "--log-opts=--all", "--redact", "--no-banner", "."],
        check=True,
    )
    print("Проверено коммитов", len(commits))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markers", type=Path)
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--history", action="store_true")
    args = parser.parse_args()
    files = index()
    markers = (
        args.markers.read_text(encoding="utf-8-sig").splitlines()
        if args.markers
        else []
    )
    validate(files, markers)
    if args.history:
        check_history(markers)
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            dest = Path(tmp) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)
        subprocess.run(["gitleaks", "dir", "--redact", "--no-banner", tmp], check=True)
    if args.zip:
        with zipfile.ZipFile(args.zip, "x") as archive:
            for name, body in sorted(files.items()):
                entry = zipfile.ZipInfo("skill-guide/" + name)
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, body, compress_type=zipfile.ZIP_DEFLATED)
    print("Проверено файлов", len(files))


if __name__ == "__main__":
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
