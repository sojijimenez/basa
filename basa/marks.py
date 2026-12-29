"""Which words to mark in text read from a picture, so they get checked against it.

Every number, unit and symbol is marked whether or not it looks right: a lost decimal point looks fine. A mark
is only a pointer. Unmarked words can be wrong too.
"""
import difflib
import re

_DIGIT = re.compile(r"[\d½¼¾⅓⅔₀-₉]")
_SYMBOL = re.compile(r"[≥≤<>=±×%°µμ‰*~^/]")
_UNIT = re.compile(r"(?i)^(mg|mcg|meg|mq|rng|µg|μg|pg|ug|ng|g|gm|kg|lbs?|l|dl|cc|m[il1|!]|mmol|mol|meq|mm|cm|iu|ui"
                   r"|m[il1|!]{0,2}u[l1|!i]|units?|tabs?|tablets?|caps?|capsules?|drops?|puffs?|bpm|mmhg|gotas"
                   r"|tabletas?|unidades|sp[o0][2₂;:]?)$")
# short words that often follow a number and are never a unit
_PLAIN = set("she he the and of to on in is at or for de y en la el por page from".split())
_EDGES = "()[]{}.,;:!?\"'“”‘’"


def _is_unit(word):
    return bool(_UNIT.match(word.strip(_EDGES)))


def _odd(word):
    """Too short or too strange to be an ordinary word, so next to a number or unit it may be a misread one."""
    bare = word.strip(_EDGES)
    return len(bare) <= 3 or not bare.isalpha()


def number_spans(text):
    """(start, end) of every number with its unit, and of every unit or symbol standing alone."""
    words = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    joined = [i > 0 and text[words[i - 1][1]:w[0]] == " " for i, w in enumerate(words)]  # same line, one space
    number = [bool(_DIGIT.search(w[2])) for w in words]
    mark = [n or bool(_SYMBOL.search(w[2])) or _is_unit(w[2]) for n, w in zip(number, words)]
    for i in range(1, len(words)):
        bare = words[i][2].strip(_EDGES)
        if joined[i] and number[i - 1] and len(bare) <= 4 and bare.lower() not in _PLAIN:
            mark[i] = True  # the word after a number is usually its unit, even when misread
        if _is_unit(words[i][2]) and _odd(words[i - 1][2]) and text[words[i - 1][1]:words[i][0]].strip(" \t") == "":
            mark[i - 1] = True  # the word before a unit is usually its amount, even when misread
    spans = []
    for i, (start, end, _) in enumerate(words):
        if not mark[i]:
            continue
        if (spans and joined[i] and mark[i - 1] and not number[i]
                and (number[i - 1] or (_is_unit(words[i][2]) and _odd(words[i - 1][2])))):
            spans[-1] = (spans[-1][0], end)  # "12.5 mg" is one mark
        else:
            spans.append((start, end))
    return spans


def doubt_spans(text, other):
    """(start, end) of the words in `text` that the second reading `other` does not agree on."""
    words = list(re.finditer(r"\S+", text))
    same = set()
    matcher = difflib.SequenceMatcher(None, [w.group() for w in words], other.split(), autojunk=False)
    for block in matcher.get_matching_blocks():
        same.update(range(block.a, block.a + block.size))
    return [w.span() for i, w in enumerate(words) if i not in same]
