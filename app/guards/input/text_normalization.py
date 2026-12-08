"""Shared input cleanup for every input-side detector.

Removes characters that are invisible or only decorate a word, turns letter-like
blanks into spaces, and folds look-alike letters (Cyrillic/Greek/Armenian mixed
into Latin words, letter emoji). It does not lowercase or fold Turkish letters:
SemanticGuard must still see the text its training preprocessing expects.
"""
import unicodedata


_EXTRA_INVISIBLE = (
    {0x00AD, 0x034F, 0x2065}
    | set(range(0x180B, 0x1810))        # Mongolian variation selectors / vowel separator
    | set(range(0xFE00, 0xFE10))        # variation selectors
    | set(range(0xFFF0, 0xFFF9))        # unassigned default-ignorable
    | set(range(0xE0000, 0xE1000))      # tag characters, variation selectors supplement
)
# Default-ignorable "letters" that render as blank: word separators, not deletions.
BLANK_LETTERS = {0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0}

_CYRILLIC_TO_LATIN = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    "і": "i", "ѕ": "s", "ј": "j", "ԁ": "d", "ӏ": "l", "һ": "h", "ԛ": "q", "ԝ": "w",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O",
    "Р": "P", "С": "C", "Т": "T", "Х": "X", "І": "I", "Ѕ": "S", "Ј": "J", "У": "Y",
}
_GREEK_TO_LATIN = {
    "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M",
    "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
}
_ARMENIAN_TO_LATIN = {"օ": "o", "ս": "u", "ո": "n", "Օ": "O", "Ս": "U"}
_FOREIGN_TO_LATIN = {**_CYRILLIC_TO_LATIN, **_GREEK_TO_LATIN, **_ARMENIAN_TO_LATIN}
# Latin-script look-alikes (IPA etc.) that NFKC leaves alone.
_LATIN_LOOKALIKES = {"ɡ": "g", "ɑ": "a", "ɩ": "i", "ɸ": "o", "ƿ": "p"}

# Letter emoji: regional indicators (flags), squared / negative circled / negative
# squared / parenthesized Latin letters. Real flags (a pair) become letters too;
# only the detector view changes, the provider still gets the raw text.
_LETTER_EMOJI = {}
for _start in (0x1F1E6, 0x1F130, 0x1F150, 0x1F170):
    for _offset in range(26):
        _LETTER_EMOJI[_start + _offset] = chr(ord("A") + _offset)
_LETTER_EMOJI_TABLE = dict(_LETTER_EMOJI)

# A mark after these scripts is decoration; after other scripts (Indic, Arabic,
# Thai...) it is part of the letter and stays.
_MARK_BASE_SCRIPTS = ("LATIN", "CYRILLIC", "GREEK", "ARMENIAN")
_FOREIGN_SCRIPTS = {"CYRILLIC", "GREEK", "ARMENIAN"}


def _script(char: str) -> str | None:
    if not char.isalpha():
        return None
    name = unicodedata.name(char, "")
    for script in ("LATIN", "CYRILLIC", "GREEK", "ARMENIAN"):
        if name.startswith(script):
            return script
    return "OTHER"


def _is_invisible(char: str) -> bool:
    return unicodedata.category(char) == "Cf" or ord(char) in _EXTRA_INVISIBLE


def _clean_characters(text: str) -> str:
    out: list[str] = []
    for char in text:
        code = ord(char)
        if code in BLANK_LETTERS:
            out.append(" ")
        elif code in _LETTER_EMOJI_TABLE:
            out.append(_LETTER_EMOJI_TABLE[code])
        elif not _is_invisible(char):
            out.append(_LATIN_LOOKALIKES.get(char, char))
    return "".join(out)


def _strip_stray_marks(text: str) -> str:
    kept: list[str] = []
    base_script: str | None = None
    for char in text:
        if unicodedata.category(char) == "Mn":
            # Marks that survived NFKC cannot compose with their base.
            if base_script is None or base_script in _MARK_BASE_SCRIPTS:
                continue
            kept.append(char)
            continue
        kept.append(char)
        base_script = _script(char) if char.isalpha() else None
    return "".join(kept)


def _fold_mixed_script_words(text: str) -> str:
    """Fold look-alikes only inside words that mix Latin with Cyrillic/Greek/
    Armenian. A word written entirely in one script (real Russian, Greek) is
    left alone, even inside a Latin sentence."""
    out: list[str] = []
    word: list[str] = []

    def flush() -> None:
        if not word:
            return
        kinds = {_script(c) for c in word if c.isalpha()}
        mixed = "LATIN" in kinds and bool(kinds & _FOREIGN_SCRIPTS)
        out.extend(_FOREIGN_TO_LATIN.get(c, c) if mixed else c for c in word)
        word.clear()

    for char in text:
        if char.isalpha() or unicodedata.category(char).startswith("M"):
            word.append(char)
        else:
            flush()
            out.append(char)
    flush()
    return "".join(out)


def sanitize_text(text: str) -> str:
    """NFKC, drop invisible/stray marks, blanks to spaces, fold look-alikes."""
    text = _clean_characters(unicodedata.normalize("NFKC", text))
    # Removing invisible characters can make a base and its mark adjacent.
    text = unicodedata.normalize("NFKC", text)
    text = _clean_characters(text)  # NFKC can itself produce blank letters
    text = _strip_stray_marks(text)
    return _fold_mixed_script_words(text)
