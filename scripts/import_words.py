"""Add the words of a dictionary or word list to the end of a language's list.

New words go after the existing ones, in the order of the source, so the
existing order is kept (some lists are sorted by how often words are used).
Words already in the list are left out, and so are entries that are not single
words: entries with digits, spaces or punctuation other than a hyphen or an
apostrophe inside the word, or the Catalan middle dot between two l's
(col·lecció). An invisible zero-width joiner or non-joiner is
kept only right after a virama, where it chooses how a consonant cluster is
drawn (Sinhala ක්‍ර). Words with letters from a script the list does not
use are left out too (a Cyrillic list gets no Latin words); --script overrides
the scripts found in the list.

Sources ending in .dic are read as Hunspell dictionaries: the word count on the
first line, affix flags (/...) and morphological fields are dropped. Affix
rules are not applied, so only the forms written in the .dic file are added.
Keep the dictionary's .aff file next to the .dic file, with the same name: it
says which entries are not words on their own (stems marked NEEDAFFIX or
ONLYINCOMPOUND, misspellings marked FORBIDDENWORD), and those are left out.
The .dic file is read in the encoding named on the SET line of the .aff file
(older dictionaries use ISO8859-2 and the like), or as UTF-8.
Sources ending in .jsonl are read as Wiktionary data extracted by Wiktextract,
such as the per-language files on kaikki.org: each headword and its inflected
forms (romanizations and other scripts left out). A form written with its
pronoun or auxiliary ("ez didim") gives each of its words. Entries that are
only misspellings are left out; --exclude-label also leaves out entries whose
every sense carries a given label, and the inflection tables of a given
template (Galician words in the reintegrationist norm, for example). A word
left out this way is not taken from the forms of other entries either.
Other sources are read as one word per line, or as one comma-separated line.

Usage:
    python scripts/import_words.py Turkish tr_TR.dic --dry-run   # only report
    python scripts/import_words.py Turkish tr_TR.dic             # add the words
    python scripts/import_words.py Croatian old.dic new.dic --exclude "yy"
    python scripts/import_words.py Malay kaikki.org-dictionary-Malay.jsonl

Afterwards run scripts/build_readme.py and scripts/validate.py, and record
the source and its license in NOTICE.md.
"""

import argparse
import codecs
import collections
import functools
import json
import re
import sys
import unicodedata
from pathlib import Path

from validate import MINOR_SCRIPT_SHARE, script_of
from wordlist import ROOT, load_languages, read_words, use_utf8_output, word_file

EXAMPLE_COUNT = 5
# Hyphens and apostrophes may join the parts of a word (alfa-čestica, Ankara'da) but not start or end one.
JOINERS = "-'’"
# The Catalan middle dot (punt volat) is written only between two l's: col·lecció, il·lusió.
MIDDLE_DOT = "·"
# A zero-width joiner or non-joiner right after a virama chooses how a consonant cluster is drawn
# (Sinhala ක්‍ර, Devanagari द्‌भ); anywhere else it is a stray invisible character.
ZERO_WIDTH = "\u200c\u200d"  # zero-width non-joiner, zero-width joiner
VIRAMA = 9  # the canonical combining class of virama signs
HUNSPELL_FLAGS = re.compile(r"(?<!\\)/.*$")
# .aff settings that mark entries which are not words on their own (PSEUDOROOT is the old name of NEEDAFFIX).
NOT_A_WORD = ("NEEDAFFIX", "PSEUDOROOT", "FORBIDDENWORD", "ONLYINCOMPOUND")
# Wiktextract forms that are not the word as written in the language: romanizations,
# spellings with extra marks (canonical), and the names of inflection tables.
WIKTIONARY_SKIP_TAGS = {"romanization", "transliteration", "canonical", "table-tags", "inflection-template", "class"}
WIKTIONARY_SKIP_POS = {"character", "symbol", "punct", "romanization"}
script = functools.lru_cache(maxsize=None)(script_of)


class AffixFlags:
    """How a Hunspell .aff file writes flags, and which flags mark entries that are not words."""

    def __init__(self, text):
        self.flag_type = "char"
        self.aliases = []  # AF lines: entries may give an alias number instead of their flags
        self.not_a_word = set()
        count_line_seen = False
        for line in text.splitlines():
            parts = line.split()
            if len(parts) < 2 or parts[0].startswith("#"):
                continue
            key, value = parts[0], parts[1]
            if key == "FLAG":
                self.flag_type = value.lower()
            elif key == "AF":
                if count_line_seen:  # the first AF line gives the number of aliases
                    self.aliases.append(self.split(value))
                count_line_seen = True
            elif key in NOT_A_WORD:
                self.not_a_word.add(value)

    def split(self, text):
        if self.flag_type == "num":
            return [flag for flag in text.split(",") if flag]
        if self.flag_type == "long":
            return [text[i:i + 2] for i in range(0, len(text), 2)]
        return list(text)

    def flags(self, text):
        if self.aliases and text.isdigit():
            index = int(text) - 1
            return set(self.aliases[index]) if 0 <= index < len(self.aliases) else set()
        return set(self.split(text))


def hunspell_words(text, field_excludes=(), affix_flags=None):
    """The words of a .dic file, and the entries that its .aff file marks as not words."""
    lines = text.splitlines()
    if lines and lines[0].strip().isdigit():
        lines = lines[1:]  # the approximate number of words
    entries = []  # (word, not a word on its own)
    for line in lines:
        if not line.strip() or line.startswith("\t"):  # lines starting with a tab are comments
            continue
        field, *fields = line.split(None, 1)  # morphological fields (po:noun ...) follow the word after whitespace
        if any(pattern.search(fields[0] if fields else "") for pattern in field_excludes):
            continue
        flags = HUNSPELL_FLAGS.search(field)
        marked = bool(affix_flags and flags and affix_flags.flags(flags.group()[1:]) & affix_flags.not_a_word)
        entries.append((HUNSPELL_FLAGS.sub("", field).replace("\\/", "/"), marked))
    words = [word for word, marked in entries if not marked]
    # a stem can also be listed on its own as a word (Galician "tiver" is both)
    plain = set(words)
    return words, [word for word, marked in entries if marked and word not in plain]


def every_sense(senses, test):
    return bool(senses) and all(test(sense) for sense in senses)


def labels(sense):
    """The qualifier and glosses of a sense, as one text: "(reintegrationist norm) inflection of piar"."""
    return " ".join([sense.get("qualifier", ""), *(sense.get("raw_glosses") or sense.get("glosses") or [])])


def wiktionary_words(lines, label_excludes=()):
    def excluded(text):
        return any(pattern.search(text) for pattern in label_excludes)

    kept = []  # (headword, forms) of each entry used
    dropped = set()  # headwords of misspelling and excluded entries
    for line in lines:
        if not line.strip():
            continue
        entry = json.loads(line)
        senses = entry.get("senses") or []
        if entry.get("pos") in WIKTIONARY_SKIP_POS:
            continue
        if (every_sense(senses, lambda sense: "misspelling" in (sense.get("tags") or []))
                or label_excludes and every_sense(senses, lambda sense: excluded(labels(sense)))):
            dropped.add(entry.get("word", ""))
            continue
        forms = []
        in_excluded_table = False
        for form in entry.get("forms") or []:
            tags = set(form.get("tags") or [])
            if "inflection-template" in tags:  # the forms after it belong to this table
                in_excluded_table = excluded(form.get("form", ""))
            if not in_excluded_table and not WIKTIONARY_SKIP_TAGS & tags:
                forms.extend(form.get("form", "").split())
        kept.append((entry.get("word", ""), forms))
    # A word whose own entries were all left out is left out too where another entry lists it as a form
    # (Galician "espanhol" is the reintegrationist spelling of "español" and an alternative form in its entry).
    dropped -= {headword for headword, _ in kept}
    return [word for headword, forms in kept for word in [headword, *forms] if word not in dropped]


def hunspell_encoding(aff_bytes):
    """The Python name of the encoding on the SET line of an .aff file; UTF-8 when there is none."""
    match = re.search(rb"^(?:\xef\xbb\xbf)?[ \t]*SET[ \t]+(\S+)", aff_bytes, re.MULTILINE)
    name = match.group(1).decode("ascii", errors="replace").lower() if match else "utf-8"
    name = name.removeprefix("microsoft-")  # microsoft-cp1251
    if name in ("utf-8", "utf8"):
        return "utf-8-sig"
    try:
        codecs.lookup(name)
    except LookupError:
        sys.exit(f"error: the .aff file names an encoding Python does not know: {name}")
    return name


def read_source(path, field_excludes=(), label_excludes=()):
    """The entries of a source, and the entries left out while reading it, by reason."""
    if path.suffix.lower() == ".dic":
        aff = path.with_suffix(".aff")
        if not aff.is_file():
            print(f"warning: {aff.name} not found next to {path.name}, so entries that the dictionary marks as "
                  "not words on their own cannot be left out", file=sys.stderr)
        aff_bytes = aff.read_bytes() if aff.is_file() else b""
        encoding = hunspell_encoding(aff_bytes)
        affix_flags = AffixFlags(aff_bytes.decode(encoding, errors="replace")) if aff_bytes else None
        words, not_words = hunspell_words(path.read_bytes().decode(encoding), field_excludes, affix_flags)
        return words, {"entries the .aff file marks as not words on their own": not_words} if not_words else {}
    text = path.read_bytes().decode("utf-8-sig")
    lines = text.splitlines()
    if path.suffix.lower() == ".jsonl":
        return wiktionary_words(lines, label_excludes), {}
    if len(lines) == 1:
        return [entry.strip() for entry in lines[0].split(",")], {}
    return [line.strip() for line in lines], {}


def main_scripts(words):
    """The scripts that at least MINOR_SCRIPT_SHARE of the letters are written in, as validate.py counts them."""
    letters = collections.Counter()
    for char, count in collections.Counter("".join(words)).items():
        if char.isalpha() and script(char):
            letters[script(char)] += count
    total = sum(letters.values())
    return {name for name, count in letters.items() if count >= MINOR_SCRIPT_SHARE * total}


def problem(word, excludes, scripts):
    if not word:
        return "empty entries"
    if any(not (unicodedata.category(c)[0] in "LM" or c in JOINERS + ZERO_WIDTH
                or (c == MIDDLE_DOT and 0 < i < len(word) - 1 and word[i - 1] in "lL" and word[i + 1] in "lL"))
           for i, c in enumerate(word)):
        return "entries with characters other than letters, hyphens and apostrophes"
    if any(c in ZERO_WIDTH and not (0 < i < len(word) - 1 and unicodedata.combining(word[i - 1]) == VIRAMA)
           for i, c in enumerate(word)):
        return "entries with a zero-width joiner or non-joiner that does not follow a virama"
    if word[0] in JOINERS or word[-1] in JOINERS:
        return "entries that start or end with a hyphen or an apostrophe"
    if scripts and any(c.isalpha() and script(c) and script(c) not in scripts for c in word):
        return f"entries with letters outside {'/'.join(sorted(scripts))}"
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
    parser.add_argument("--exclude-field", action="append", default=[], metavar="REGEX",
                        help="leave out Hunspell entries whose morphological fields match this regular expression, "
                             "e.g. \"po:antropónimo\" for personal names; entries without fields are matched "
                             "as an empty string, so \"^$\" leaves them out (can be repeated)")
    parser.add_argument("--exclude-label", action="append", default=[], metavar="REGEX",
                        help="leave out Wiktionary entries whose every sense has a qualifier or gloss matching this "
                             "regular expression, and inflection tables whose template name matches it, e.g. "
                             "\"reintegrationist (norm|spelling)\" and \"^gl-reinteg\" (can be repeated)")
    parser.add_argument("--skip-capitalized", action="store_true",
                        help="leave out entries that start with a capital letter, such as names")
    parser.add_argument("--script", action="append", default=[], metavar="NAME",
                        help="accept only letters of this script, e.g. LATIN or CYRILLIC (can be repeated; "
                             "default: the scripts the list is written in)")
    parser.add_argument("--sample", type=int, default=20, metavar="N", help="show N of the added words (default 20)")
    parser.add_argument("--dry-run", action="store_true", help="only report, do not change the word list")
    args = parser.parse_args()

    if args.language not in {lang["name"] for lang in load_languages()}:
        sys.exit(f"error: {args.language} is not listed in languages.json")
    path = word_file(args.language)
    if not path.is_file():
        sys.exit(f"error: {path.relative_to(ROOT).as_posix()} does not exist")
    excludes = [re.compile(pattern) for pattern in args.exclude]
    field_excludes = [re.compile(pattern) for pattern in args.exclude_field]
    label_excludes = [re.compile(pattern) for pattern in args.exclude_label]

    existing = read_words(args.language)
    known = {unicodedata.normalize("NFC", word) for word in existing}
    scripts = {name.upper() for name in args.script} or main_scripts(existing)
    print(f"{path.relative_to(ROOT).as_posix()}: {len(existing):,} words, written in {'/'.join(sorted(scripts))}")

    added = []
    for source in args.sources:
        entries, skipped = read_source(source, field_excludes, label_excludes)
        total = len(entries) + sum(len(words) for words in skipped.values())
        added_before = len(added)
        for entry in entries:
            word = entry.strip()
            reason = problem(word, excludes, scripts)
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
        print(f"\n{source.name}: {total:,} entries, {len(added) - added_before:,} new words")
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
