"""Add the words of a dictionary or word list to the end of a language's list.

New words go after the existing ones, in the order of the source, so the
existing order is kept (some lists are sorted by how often words are used).
Words already in the list are left out, and so are entries that are not single
words: entries with digits, spaces or punctuation other than a hyphen or an
apostrophe inside the word.

Sources ending in .dic are read as Hunspell dictionaries: the word count on the
first line, affix flags (/...) and morphological fields are dropped. Affix
rules are not applied, so only the forms written in the .dic file are added.
Other sources are read as one word per line, or as one comma-separated line.

Usage:
    python scripts/import_words.py Turkish tr_TR.dic --dry-run   # only report
    python scripts/import_words.py Turkish tr_TR.dic             # add the words
    python scripts/import_words.py Croatian old.dic new.dic --exclude "yy"

Afterwards run scripts/build_readme.py and scripts/validate.py, and record
the source and its license in NOTICE.md.
"""

import argparse
import re
import sys
import unicodedata
from pathlib import Path

from wordlist import ROOT, load_languages, read_words, use_utf8_output, word_file

EXAMPLE_COUNT = 5
# Hyphens and apostrophes may join the parts of a word (alfa-čestica, Ankara'da) but not start or end one.
JOINERS = "-'’"
HUNSPELL_FLAGS = re.compile(r"(?<!\\)/.*$")


def hunspell_words(text):
    lines = text.splitlines()
    if lines and lines[0].strip().isdigit():
        lines = lines[1:]  # the approximate number of words
    words = []
    for line in lines:
        if not line.strip() or line.startswith("\t"):  # lines starting with a tab are comments
            continue
        field = line.split(None, 1)[0]  # morphological fields follow the word after whitespace
        words.append(HUNSPELL_FLAGS.sub("", field).replace("\\/", "/"))
    return words


def read_source(path):
    text = path.read_bytes().decode("utf-8-sig")
    if path.suffix.lower() == ".dic":
        return hunspell_words(text)
    lines = text.splitlines()
    if len(lines) == 1:
        return [entry.strip() for entry in lines[0].split(",")]
    return [line.strip() for line in lines]


def problem(word, excludes):
    if not word:
        return "empty entries"
    if any(not (unicodedata.category(c)[0] in "LM" or c in JOINERS) for c in word):
        return "entries with characters other than letters, hyphens and apostrophes"
    if word[0] in JOINERS or word[-1] in JOINERS:
        return "entries that start or end with a hyphen or an apostrophe"
    if any(pattern.search(word) for pattern in excludes):
        return "entries matching --exclude"
    return None


def examples(items):
    shown = ", ".join(f'"{item}"' for item in items[:EXAMPLE_COUNT])
    return shown + (", ..." if len(items) > EXAMPLE_COUNT else "")


def spread(items, count):
    """Up to count items taken at even steps, for a sample that covers the whole list."""
    if len(items) <= count:
        return items
    step = len(items) / count
    return [items[int(i * step)] for i in range(count)]


def main():
    use_utf8_output()
    parser = argparse.ArgumentParser(description="Add words from a dictionary or word list to a language's list.")
    parser.add_argument("language", help="language name as in languages.json, e.g. Turkish")
    parser.add_argument("sources", nargs="+", type=Path, help="dictionary (.dic) or word list files")
    parser.add_argument("--exclude", action="append", default=[], metavar="REGEX",
                        help="leave out entries matching this regular expression (can be repeated)")
    parser.add_argument("--skip-capitalized", action="store_true",
                        help="leave out entries that start with a capital letter, such as names")
    parser.add_argument("--sample", type=int, default=20, metavar="N", help="show N of the added words (default 20)")
    parser.add_argument("--dry-run", action="store_true", help="only report, do not change the word list")
    args = parser.parse_args()

    if args.language not in {lang["name"] for lang in load_languages()}:
        sys.exit(f"error: {args.language} is not listed in languages.json")
    path = word_file(args.language)
    if not path.is_file():
        sys.exit(f"error: {path.relative_to(ROOT).as_posix()} does not exist")
    excludes = [re.compile(pattern) for pattern in args.exclude]

    existing = read_words(args.language)
    known = {unicodedata.normalize("NFC", word) for word in existing}
    print(f"{path.relative_to(ROOT).as_posix()}: {len(existing):,} words")

    added = []
    for source in args.sources:
        entries = read_source(source)
        skipped = {}
        for entry in entries:
            word = entry.strip()
            reason = problem(word, excludes)
            if reason is None and args.skip_capitalized and word[0].isupper():
                reason = "capitalized entries (--skip-capitalized)"
            if reason is None:
                key = unicodedata.normalize("NFC", word)
                if key in known:
                    reason = "words already in the list, or repeated in the sources"
                else:
                    known.add(key)
                    added.append(word)
                    continue
            skipped.setdefault(reason, []).append(word)
        new_count = len(entries) - sum(len(words) for words in skipped.values())
        print(f"\n{source.name}: {len(entries):,} entries, {new_count:,} new words")
        for reason, words in skipped.items():
            print(f"  left out {len(words):,} {reason}: {examples(words)}")

    print(f"\n{len(added):,} new words; {args.language} would have {len(existing) + len(added):,}.")
    if added and args.sample > 0:
        print(f"Sample: {', '.join(spread(added, args.sample))}")
    if args.dry_run or not added:
        print("The word list was not changed.")
        return 0

    text = path.read_bytes().decode("utf-8").rstrip()
    path.write_bytes((text + ("," if text else "") + ",".join(added)).encode("utf-8"))
    print(f"Added them to the end of {path.relative_to(ROOT).as_posix()}.")
    print("Next: run scripts/build_readme.py and scripts/validate.py, and record the source in NOTICE.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
