"""Check word lists against the rules in CONTRIBUTING.md.

Errors break a rule that holds for every language, and make the check fail.
Warnings point at entries that are often noise (numbers, symbols, phrases,
words in another script) but can be legitimate in some languages, so they
never fail the check.

Usage:
    python scripts/validate.py                              # every language
    python scripts/validate.py Turkish German               # only these
    python scripts/validate.py --changed-since origin/main  # only changed lists
"""

import argparse
import collections
import filecmp
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

from wordlist import NON_LANGUAGE_DIRS, OLD_NAMES, ROOT, load_languages, use_utf8_output, word_file

EXAMPLE_COUNT = 5
# Apostrophes, hyphens, periods and colons are left out on purpose:
# languages use them inside words (o'zbek, Tel-Aviv, E4:an).
SUSPICIOUS_PUNCTUATION = set('()[]{}<>/\\@#*_&;!?"|%')
# A script used by less than this share of the letters counts as foreign.
MINOR_SCRIPT_SHARE = 0.02
CONTROL_CHARS = re.compile(r"[\x00-\x09\x0b\x0c\x0e-\x1f\x7f-\x9f]")  # line breaks are reported on their own
# Characters that draw nothing on their own: format characters (zero-width joiner, soft hyphen)
# and combining marks, which need a letter to sit on.
INVISIBLE_CATEGORIES = ("Cf", "Mn", "Me")
# Format characters that only steer line breaking, hyphenation or text direction, so they never belong in a word:
# zero-width space, soft hyphen, word joiner, byte order mark, and direction marks, embeddings and isolates.
# The zero-width joiner and non-joiner are not among them: they choose letter shapes (Sinhala ක්‍ර, Persian می‌روم).
HIDDEN_CHARS = {"\u200b", "\u00ad", "\u2060", "\ufeff", "\u200e", "\u200f",
                *map(chr, range(0x202a, 0x202f)), *map(chr, range(0x2066, 0x206a))}
IN_GITHUB_ACTIONS = os.environ.get("GITHUB_ACTIONS") == "true"


class Report:
    def __init__(self, path):
        self.path = path
        self.errors = []
        self.warnings = []


def examples(items, show=lambda item: f'"{shorten(item)}"'):
    shown = ", ".join(show(item) for item in items[:EXAMPLE_COUNT])
    return shown + (", ..." if len(items) > EXAMPLE_COUNT else "")


def shorten(text, limit=40):
    return text if len(text) <= limit else text[:limit] + "…"


def entries_with(text, chars):
    """Distinct stripped entries that contain any of chars, in file order."""
    if not chars:
        return []
    char_class = "".join(re.escape(c) for c in sorted(chars))
    # The lookbehind anchors matches to entry starts, which keeps the scan linear.
    found = re.findall(f"(?<![^,\r\n])[^,\r\n]*[{char_class}][^,\r\n]*", text)
    return list(dict.fromkeys(entry.strip() for entry in found))


def script_of(char):
    name = unicodedata.name(char, "").removeprefix("HALFWIDTH ").removeprefix("FULLWIDTH ")
    if name.startswith("CJK"):
        return "CJK"
    # "KATAKANA-HIRAGANA PROLONGED SOUND MARK" belongs to katakana.
    script = name.split(" ", 1)[0].split("-", 1)[0]
    # Modifier letters (Hawaiian ʻokina) and combining marks belong to no script.
    return None if script in ("", "MODIFIER", "COMBINING") else script


def check_file(name):
    path = word_file(name)
    report = Report(path.relative_to(ROOT).as_posix())
    raw = path.read_bytes()

    if raw.startswith(b"\xef\xbb\xbf"):
        report.errors.append("the file starts with a byte order mark (BOM); save it as UTF-8 without BOM")
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        report.errors.append(f"the file is not valid UTF-8 (first bad byte at offset {e.start})")
        return report

    entries = text.split(",")
    words = [entry.strip() for entry in entries if entry.strip()]
    if not words:
        report.errors.append("the file has no words")
        return report
    char_counts = collections.Counter(text)

    line_breaks = char_counts["\n"] + char_counts["\r"] - text.count("\r\n")
    if line_breaks:
        report.errors.append(f"{line_breaks} line break(s); all words must be on a single line")

    # Not stripped: strip() would remove the very control characters to show.
    controls = list(dict.fromkeys(
        re.findall(rf"(?<![^,\r\n])[^,\r\n]*{CONTROL_CHARS.pattern}[^,\r\n]*", text)))
    if controls:
        report.errors.append(f"{len(controls)} entries contain invisible control characters such as tabs: "
                             f"{examples(controls, show=repr)}")

    if "\ufffd" in char_counts:
        broken = entries_with(text, {"\ufffd"})
        report.errors.append(f"{len(broken)} entries contain the replacement character U+FFFD (�), "
                             f"left behind by a broken encoding conversion: {examples(broken)}")

    invisible = {c for c in char_counts if unicodedata.category(c) in INVISIBLE_CATEGORIES}
    blank = [entry for entry in entries_with(text, invisible) if all(c in invisible for c in entry)]
    if blank:
        report.errors.append(f"{len(blank)} entries have no visible character, only zero-width or combining ones: "
                             + examples(blank, show=lambda entry: '"%s"' % " ".join(f"U+{ord(c):04X}" for c in entry)))

    hidden = [entry for entry in entries_with(text, HIDDEN_CHARS & char_counts.keys()) if entry not in blank]
    if hidden:
        report.errors.append(f"{len(hidden)} entries contain a hidden character, such as a zero-width space, "
                             f"soft hyphen or byte order mark, that makes them differ from the same word without it: "
                             + examples(hidden, show=lambda entry: '"%s"' % "".join(
                                 f"<U+{ord(c):04X}>" if c in HIDDEN_CHARS else c for c in shorten(entry))))

    empty = [i for i, entry in enumerate(entries) if not entry.strip()]
    if empty:
        i = empty[0]
        context = ",".join(e.strip() for e in entries[max(0, i - 1):i + 2])
        report.errors.append(f"{len(empty)} empty entries (two commas in a row, or a comma at the start or end), "
                             f'first at entry #{i + 1}: "{shorten(context)}"')

    padded = []
    for entry in entries:
        entry = entry.replace("\r", "").replace("\n", "")
        if entry.strip() and entry != entry.strip() and not CONTROL_CHARS.search(entry):
            padded.append(entry)
    if padded:
        report.errors.append(f"{len(padded)} entries have spaces around them (no space after commas): "
                             f"{examples(padded, show=repr)}")

    counts = collections.Counter(words)
    duplicates = sorted((w for w, n in counts.items() if n > 1), key=counts.get, reverse=True)
    if duplicates:
        extra = len(words) - len(counts)
        report.errors.append(f"{extra} duplicate entries ({len(duplicates)} words appear more than once): "
                             + examples(duplicates, show=lambda w: '"%s" ×%d' % (shorten(w), counts[w])))

    # NFC is not required (Hindi lists often use precomposed nukta letters),
    # but two spellings of the same word that only differ in encoding are duplicates.
    if not unicodedata.is_normalized("NFC", text):
        forms = collections.defaultdict(list)
        for word in counts:
            forms[unicodedata.normalize("NFC", word)].append(word)
        twins = [word for word, spellings in forms.items() if len(spellings) > 1]
        if twins:
            report.errors.append(f"{len(twins)} words appear more than once, encoded with different but identical-looking "
                                 f"Unicode sequences (e.g. precomposed vs. combined vowel signs): {examples(twins)}")

    check_suspicious_entries(text, char_counts, report)
    return report


def check_suspicious_entries(text, char_counts, report):
    chars = set(char_counts)

    with_digits = entries_with(text, {c for c in chars if unicodedata.category(c) == "Nd"})
    if with_digits:
        report.warnings.append(f"{len(with_digits)} entries contain digits; often numbers or scraping noise, "
                               f"though some words are written with digits (catch-22, 第1版): {examples(with_digits)}")

    symbols = {c for c in chars
               if c != "\ufffd"  # already an error
               and (unicodedata.category(c).startswith("S")
                    or unicodedata.normalize("NFKC", c) in SUSPICIOUS_PUNCTUATION)}
    with_symbols = entries_with(text, symbols)
    if with_symbols:
        report.warnings.append(f"{len(with_symbols)} entries contain symbols or brackets that are rarely part of a word: "
                               f"{examples(with_symbols)}")

    phrases = list(dict.fromkeys(re.findall(r"(?<![^,\s])[^,\s]+(?:[^\S\r\n]+[^,\s]+)+", text)))
    if phrases:
        report.warnings.append(f"{len(phrases)} entries contain spaces; fine for multi-word expressions "
                               f"some languages list as one word: {examples(phrases)}")

    edge_hyphens = list(dict.fromkeys(
        re.findall(r"(?<![^,\r\n])[^\S\r\n]*(-[^,\r\n]*)", text)
        + re.findall(r"(?<![^,\r\n])([^,\r\n]*-)[^\S\r\n]*(?=[,\r\n]|$)", text)))
    if edge_hyphens:
        report.warnings.append(f"{len(edge_hyphens)} entries start or end with a hyphen; affixes, "
                               f"or pieces of a hyphenated word that was split: {examples(edge_hyphens)}")

    letters = collections.Counter()
    for c in chars:
        if c.isalpha() and script_of(c):
            letters[script_of(c)] += char_counts[c]
    major = {s for s, n in letters.items() if n >= MINOR_SCRIPT_SHARE * sum(letters.values())}
    minor_chars = {c for c in chars if c.isalpha() and script_of(c) and script_of(c) not in major}
    foreign = [entry for entry in entries_with(text, minor_chars)
               if not any(script_of(c) in major for c in entry if c.isalpha())]
    if foreign:
        report.warnings.append(f"{len(foreign)} entries use no {'/'.join(sorted(major))} letters, "
                               f"which most of the list is written in; possibly words from another language: "
                               f"{examples(foreign)}")


def check_structure(names):
    problems = []
    for name, count in collections.Counter(names).items():
        if count > 1:
            problems.append(f"languages.json lists {name} {count} times")
    for name in dict.fromkeys(names):
        if not word_file(name).is_file():
            problems.append(f"{name} is listed in languages.json but {name}/{name}.txt does not exist")
    for folder in ROOT.iterdir():
        if folder.is_dir() and not folder.name.startswith(".") \
                and folder.name not in {*names, *OLD_NAMES, *NON_LANGUAGE_DIRS}:
            problems.append(f"the folder {folder.name}/ is not listed in languages.json")
    for path in ROOT.glob("*.txt"):
        problems.append(f"{path.name} is in the top folder; a word list belongs in "
                        f"{path.stem}/{path.stem}.txt, in a folder named after the language")
    for name in dict.fromkeys([*names, *OLD_NAMES]):
        folder = ROOT / name
        # An old folder also holds a note that points to the new one.
        allowed = [f"{name}.txt", "README.md"] if name in OLD_NAMES else [f"{name}.txt"]
        if folder.is_dir():
            for path in folder.iterdir():
                # Hidden files are system clutter such as .DS_Store, not part of a contribution.
                if path.name not in allowed and not path.name.startswith("."):
                    problems.append(f"{name}/{path.name} should not be there; "
                                    f"the {name}/ folder holds only {' and '.join(allowed)}")
    for old, new in OLD_NAMES.items():
        copy, original = word_file(old), word_file(new)
        if not (copy.is_file() and original.is_file() and filecmp.cmp(copy, original, shallow=False)):
            problems.append(f"{old}/{old}.txt must be an exact copy of {new}/{new}.txt, because other projects still "
                            f"download it by the old name; make changes in {new}/{new}.txt, then copy it over "
                            f"{old}/{old}.txt")
    return problems


# The language codes every languages.json entry carries; "sources" and "license" are copied
# from NOTICE.md by build_readme.py, which checks them.
CODE_FIELDS = {
    "iso639_1": (re.compile(r"[a-z]{2}"), "the two-letter ISO 639-1 code (\"tr\"), or null if the language has none"),
    "iso639_3": (re.compile(r"[a-z]{3}"), "the three-letter ISO 639-3 code (\"tur\")"),
    "script": (re.compile(r"[A-Z][a-z]{3}"), "the four-letter ISO 15924 code of the script the list is written in (\"Latn\")"),
}


def check_codes(languages):
    problems = []
    for lang in languages:
        for field, (pattern, meaning) in CODE_FIELDS.items():
            value = lang.get(field, ...)
            if not (field == "iso639_1" and value is None
                    or isinstance(value, str) and pattern.fullmatch(value)):
                problems.append(f'{lang["name"]}: "{field}" must be {meaning}, found: '
                                f'{"nothing" if value is ... else json.dumps(value, ensure_ascii=False)}')
    for field in ("iso639_1", "iso639_3"):
        codes = collections.Counter(lang.get(field) for lang in languages if isinstance(lang.get(field), str))
        for code, count in codes.items():
            if count > 1:
                users = ", ".join(lang["name"] for lang in languages if lang.get(field) == code)
                problems.append(f'"{field}" {code} is used by {count} languages: {users}')
    return problems


def changed_languages(ref, names):
    """Languages whose folder changed since ref, or None when that cannot be told."""
    if not ref.strip("0"):  # GitHub sends an all-zero ref for a newly pushed branch
        return None
    try:
        result = subprocess.run(["git", "diff", "--name-only", "-z", f"{ref}...HEAD"],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    except OSError as e:
        print(f"warning: cannot run git: {e}")
        return None
    if result.returncode != 0:
        print(f"warning: cannot diff against {ref}: {result.stderr.strip()}")
        return None
    changed = {Path(path).parts[0] for path in result.stdout.split("\0") if path}
    return [name for name in names if name in changed]


def annotate(level, path, message):
    if IN_GITHUB_ACTIONS:
        message = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level} file={path}::{message}")


def main():
    use_utf8_output()
    parser = argparse.ArgumentParser(description="Check word lists for format problems.")
    parser.add_argument("languages", nargs="*", help="languages to check (default: all)")
    parser.add_argument("--changed-since", metavar="REF",
                        help="only check word lists changed between this git ref and HEAD")
    args = parser.parse_args()

    languages = load_languages()
    names = [lang["name"] for lang in languages]
    failed = False

    for problem in check_structure(names) + check_codes(languages):
        print(f"error: {problem}")
        annotate("error", "languages.json", problem)
        failed = True

    if args.languages:
        unknown = [name for name in args.languages if name not in names]
        for name in unknown:
            print(f"error: {name} is not listed in languages.json")
        failed |= bool(unknown)
        targets = [name for name in args.languages if name in names]
    elif args.changed_since:
        targets = changed_languages(args.changed_since, names)
        if targets is None:
            print("Checking every word list instead.")
            targets = names
        elif not targets:
            print("No word lists changed.")
    else:
        targets = names
    targets = [name for name in dict.fromkeys(targets) if word_file(name).is_file()]

    with_errors = with_warnings = 0
    for name in targets:
        report = check_file(name)
        status = "FAIL" if report.errors else "warn" if report.warnings else "ok"
        print(f"{status:4}  {report.path}", flush=True)
        for message in report.errors:
            print(f"      error: {message}")
            annotate("error", report.path, message)
        for message in report.warnings:
            print(f"      warning: {message}")
            annotate("warning", report.path, message)
        with_errors += bool(report.errors)
        with_warnings += bool(report.warnings)

    if targets:
        print(f"\nChecked {len(targets)} word list(s): {with_errors} with errors, {with_warnings} with warnings.")
    return 1 if failed or with_errors else 0


if __name__ == "__main__":
    sys.exit(main())
