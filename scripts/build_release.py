"""Build the one-word-per-line downloads that are attached to a GitHub release.

The zip holds every word list with one word per line (UTF-8 without BOM, LF line
breaks, in the same order as the repository list), plus LICENSE, NOTICE.md,
languages.json and a short README.txt. The same lists are also written one file per
language as lines/<Language>-lines.txt (spaces in the name become underscores), so
a single language can be downloaded from the release without the whole zip, and the
link .../releases/latest/download/<Language>-lines.txt always points at the newest
release. A language whose folder was renamed also gets a file under its old name, so
that links to it keep working. The repository lists themselves stay comma-separated.

Usage:
    python scripts/build_release.py 3.0.0              # writes dist/all-words-v3.0.0-lines.zip and dist/lines/
    python scripts/build_release.py 3.0.0 --out DIR    # writes them to DIR instead
"""

import argparse
import re
import sys
import zipfile
from pathlib import Path

from wordlist import LANGUAGES_FILE, OLD_NAMES, ROOT, load_languages, read_words, use_utf8_output

README_TEXT = """all-words-in-all-languages v{version}
https://github.com/eymenefealtun/all-words-in-all-languages

This archive holds the word lists of {count} languages ({words:,} words) with one word
per line: <Language>.txt, UTF-8 without BOM, LF line breaks. The words are in the same
order as in the repository, where each list is a single comma-separated line.

languages.json  every language with its English and native name, ISO 639 codes,
                script (ISO 15924), sources and license
NOTICE.md       the source and license of every word list
LICENSE         CC BY 4.0, for the compilation; each list also keeps the license
                of its source (see NOTICE.md)
"""


def main():
    use_utf8_output()
    parser = argparse.ArgumentParser(description="Build the one-word-per-line release zip and single-language files.")
    parser.add_argument("version", help="release version without the v, e.g. 3.0.0 or 3.1.0-rc.1")
    parser.add_argument("--out", type=Path, default=ROOT / "dist", help="output folder (default: dist/)")
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", args.version):
        sys.exit(f"error: the version must look like 3.0.0 or 3.1.0-rc.1, found: {args.version}")

    top = f"all-words-v{args.version}"
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{top}-lines.zip"
    lines_dir = args.out / "lines"
    lines_dir.mkdir(exist_ok=True)
    languages = load_languages()
    total = singles = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for lang in languages:
            words = read_words(lang["name"])
            total += len(words)
            text = "\n".join(words) + "\n"
            zf.writestr(f"{top}/{lang['name']}.txt", text)
            for name in [lang["name"], *(old for old, new in OLD_NAMES.items() if new == lang["name"])]:
                single = lines_dir / f"{name.replace(' ', '_')}-lines.txt"
                single.write_bytes(text.encode("utf-8"))
                singles += 1
            print(f"{lang['name']}: {len(words):,} words", flush=True)
        for name in ("LICENSE", "NOTICE.md"):
            zf.write(ROOT / name, f"{top}/{name}")
        zf.write(LANGUAGES_FILE, f"{top}/languages.json")
        zf.writestr(f"{top}/README.txt", README_TEXT.format(version=args.version, count=len(languages), words=total))
    print(f"\nWrote {path} ({path.stat().st_size / 1e6:.0f} MB, {len(languages)} languages, {total:,} words)")
    print(f"and {singles} single-language files in {lines_dir}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
