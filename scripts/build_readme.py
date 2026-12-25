"""Regenerate the "Available Languages" table in README.md from languages.json,
and copy the sources and license of every language from NOTICE.md into languages.json.

The word count of a language is the number of distinct words in its list.
NOTICE.md is where sources are recorded; the "sources" and "license" fields
of languages.json are only a machine-readable copy of its table.

Usage:
    python scripts/build_readme.py           # rewrite README.md
    python scripts/build_readme.py --check   # fail if README.md or languages.json is out of date
"""

import argparse
import difflib
import json
import re
import sys
from urllib.parse import quote

from wordlist import LANGUAGES_FILE, ROOT, load_languages, read_words, use_utf8_output, word_file

README = ROOT / "README.md"
NOTICE = ROOT / "NOTICE.md"
# Links into this repository (such as the pull request that added a list) are not sources.
REPO_URL = "https://github.com/eymenefealtun/all-words-in-all-languages"
LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
START_MARKER = "<!-- languages:start -->"
END_MARKER = "<!-- languages:end -->"
FILE_URL = "https://github.com/eymenefealtun/all-words-in-all-languages/blob/main/{0}/{0}.txt"
# The website names the page of a language after its ISO 639 code. The page of a new language exists once the site is updated.
SITE_URL = "https://allwordsinalllanguages.com/{}/"


def cell(text):
    return text.replace("|", "\\|")


def languages_section():
    languages = sorted(load_languages(), key=lambda lang: lang["name"].casefold())
    lines = [
        f"## Available Languages ({len(languages)})",
        "",
        "| 🌐 Language Name | Language Native Name | Number of Words | Word File | Website |",
        "| --- | --- | --: | --- | --- |",
    ]
    for lang in languages:
        name = lang["name"]
        if not word_file(name).is_file():
            sys.exit(f"error: {name} is listed in languages.json but {name}/{name}.txt does not exist")
        count = len(set(read_words(name)))
        code = lang["iso639_1"] or lang["iso639_3"]
        lines.append(f"| {cell(name)} | {cell(lang['native'])} | {count:,} "
                     f"| [Words]({FILE_URL.format(quote(name))}) | [Browse]({SITE_URL.format(code)}) |")
    return lines


def notice_rows():
    """Map each language to the source and license cells of its row in the NOTICE.md table."""
    rows = {}
    with open(NOTICE, encoding="utf-8") as f:
        for line in f:
            cells = [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
            first = LINK.fullmatch(cells[0]) if cells else None
            name = first.group(1) if first else None
            if name and first.group(2) in (f"{name}/{name}.txt", quote(f"{name}/{name}.txt")) and len(cells) == 4:
                rows[name] = cells[1], cells[2]
    return rows


def languages_json(languages, newline):
    """languages.json with the sources and license of every language taken from NOTICE.md."""
    rows = notice_rows()
    entries = []
    for lang in languages:
        name = lang["name"]
        if name not in rows:
            sys.exit(f"error: {name} has no row in the table of NOTICE.md; add one with its source and license")
        source, license_ = rows[name]
        sources = [{"name": text, "url": url} for text, url in LINK.findall(source) if not url.startswith(REPO_URL)]
        entry = {key: value for key, value in lang.items() if key not in ("sources", "license")}
        entry.update(sources=sources, license=LINK.sub(r"\1", license_))
        entries.append("  " + json.dumps(entry, ensure_ascii=False))
    return "[" + newline + ("," + newline).join(entries) + newline + "]" + newline


def main():
    use_utf8_output()
    parser = argparse.ArgumentParser(description="Regenerate the language table in README.md.")
    parser.add_argument("--check", action="store_true", help="only report whether README.md is up to date")
    args = parser.parse_args()

    # newline="" keeps the file's own line endings.
    with open(README, encoding="utf-8", newline="") as f:
        readme = f.read()
    if START_MARKER not in readme or END_MARKER not in readme:
        print(f"error: README.md must contain {START_MARKER} and {END_MARKER} around the language table")
        return 1
    newline = "\r\n" if "\r\n" in readme else "\n"
    before, rest = readme.split(START_MARKER, 1)
    current, after = rest.split(END_MARKER, 1)
    section = newline + newline.join(languages_section()) + newline

    with open(LANGUAGES_FILE, encoding="utf-8", newline="") as f:
        current_json = f.read()
    new_json = languages_json(load_languages(), "\r\n" if "\r\n" in current_json else "\n")

    outdated = [(path, old, new) for path, old, new in
                ((README, before + START_MARKER + current + END_MARKER + after,
                  before + START_MARKER + section + END_MARKER + after),
                 (LANGUAGES_FILE, current_json, new_json)) if old != new]
    if not outdated:
        print("README.md and languages.json are up to date.")
        return 0

    if args.check:
        for path, old, new in outdated:
            diff = difflib.unified_diff(old.splitlines(), new.splitlines(), path.name, "expected", lineterm="", n=0)
            print("\n".join(diff))
        names = " and ".join(path.name for path, _, _ in outdated)
        print(f"\nerror: {names} {'is' if len(outdated) == 1 else 'are'} out of date. Run `python scripts/build_readme.py` and commit the result.")
        return 1
    for path, _, new in outdated:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        print(f"{path.name} updated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
