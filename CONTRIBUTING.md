# Contributing

Thanks for helping. You can add a new language, add words to an existing list from a new source, or fix problems in a list.

## Before you start

- **Every word needs a source.** Use a source you can link to and that allows redistribution, such as public domain, CC0, MIT, BSD, Apache-2.0, CC BY, CC BY-SA, GPL, LGPL or MPL. Lists from sources that publish no license cannot be accepted.
- **Record the source** and its license in [NOTICE.md](NOTICE.md).
- **Licensing of your changes.** By contributing, you agree that your changes are published under this repository's licenses: [CC BY 4.0](LICENSE) for word lists and `languages.json`, and [MIT](scripts/LICENSE) for code. Word lists also keep the license of their source.
- **Do not rename folders or files.** Other projects download the lists by their path, so a rename breaks them. For the same reason `Ukranian/`, the old, misspelled name of `Ukrainian/`, stays as an exact copy: make changes in `Ukrainian/Ukrainian.txt`, then copy it over `Ukranian/Ukranian.txt`.

## Add a new language

1. [Fork](https://github.com/eymenefealtun/all-words-in-all-languages/fork) the repository.
2. Create a folder named after the language in English, and inside it a file with the same name: `YourLanguage/YourLanguage.txt` (for example `Kabyle/Kabyle.txt`). Follow the [format rules](#format-rules).
3. Add the language to [`languages.json`](languages.json) with its English name (the same as the folder name), its native name, its [ISO 639](https://iso639-3.sil.org/code_tables/639/data) codes and the [ISO 15924](https://www.unicode.org/iso15924/iso15924-codes.html) code of the script your list is written in:

    ```json
    {"name": "YourLanguage", "native": "Native name of your language", "iso639_1": "xx", "iso639_3": "xxx", "script": "Latn"},
    ```

    Use `null` (without quotes) for `iso639_1` if the language has no two-letter code. Separate entries with commas, but do not put a comma after the last one. Do not write the `sources` and `license` fields yourself: `build_readme.py` copies them from NOTICE.md (step 4).
4. Add a row for the language to the table in [NOTICE.md](NOTICE.md) with the source link and its license.
5. [Check your changes](#check-your-changes) and open a pull request.

## Add words to an existing list

1. Add the new words **at the end** of the list. Do not reorder the existing words; some lists are sorted by how often words are used.
2. Leave out words that are already in the list.
3. Add the new source to the language's row in [NOTICE.md](NOTICE.md). `build_readme.py` copies it into `languages.json`.
4. [Check your changes](#check-your-changes) and open a pull request.

## Fix a list

To remove wrong entries (words from another language, names, broken text), explain in the pull request why they are wrong and give a few examples. To report a problem without fixing it yourself, [open an issue](https://github.com/eymenefealtun/all-words-in-all-languages/issues/new/choose).

## Format rules

- **One line:** all words on a **single line**, separated by commas, with no spaces after the commas. **No line breaks**, not even at the end of the file.
- **No empty entries:** no `,,`, no comma at the start or end, and no entry made only of invisible characters (such as a zero-width joiner).
- **No hidden characters:** no zero-width spaces, soft hyphens or byte order marks inside words. They cannot be seen, but they make a word differ from the same word without them.
- **Case:** lowercase, unless the language requires capital letters.
- **Encoding:** UTF-8 without BOM.
- **Unique words:** no duplicates within a file.

## Check your changes

With [Python](https://www.python.org/downloads/) 3.9 or newer, run from the repository folder:

```
python scripts/validate.py YourLanguage
python scripts/build_readme.py
```

Put the name in quotes if it contains a space: `python scripts/validate.py "Haitian Creole"`.

- `validate.py` reports **errors**, which must be fixed (line breaks, empty or invisible entries, hidden characters inside words, duplicates, files in the wrong place), and **warnings**, which are worth a look but fine if your language really writes words that way (digits, symbols, spaces, another alphabet).
- `build_readme.py` updates the **Available Languages** table in `README.md`: it sorts the languages, counts the words and updates the language count. Do not edit the table by hand. It also copies the sources and licenses from the table in `NOTICE.md` into the `sources` and `license` fields of `languages.json`.

The same checks run automatically on every pull request.
