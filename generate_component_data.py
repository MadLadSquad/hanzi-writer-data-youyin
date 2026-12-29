#!/usr/bin/env python3
"""
Generates the component breakdown of every CJK character that has stroke data: the parts it is made
of, which of them is the radical, which one carries its meaning or its sound, and where the character
comes from. The data is taken from the dictionaries of Make Me a Hanzi and AnimCJK, which come with the
ThirdParty submodules. Both dictionaries are licensed under the LGPL-3.0, and so is the output.

The result is a single file named after the hash of its content, so its URL never serves anything else:

    character-map-components/<sha256>.json
    {
        "chars": {
            "好": { "c": "女子", "r": "女", "h": "A woman 女 with a son 子" },
            "語": { "c": "言吾", "r": "言", "s": "言", "p": "吾" },
            ...
        },
        "gloss": { "女": "woman", ... }
    }

    c  the components, in writing order. Missing when the character can't be broken down further
    r  the radical
    s  the component that carries the meaning (pictophonetic characters only)
    p  the component that carries the sound (pictophonetic characters only)
    h  the origin of the character, in English (ideographic and pictographic characters only)

Regional variants ("漢-jp", "漢-ko") are only listed when they are broken down differently from the
character without the postfix.

generate_character_map.py calls this and records the file name in character-map-chunks.json.
"""
import hashlib
import json
import os
import re
import unicodedata

OUTPUT_DIR = "character-map-components"
ANIMCJK_DIR = "ThirdParty/hanzi-writer-data-jp/vendor/animCJK"
MAKEMEAHANZI_DIR = "ThirdParty/hanzi-writer-data-zh/vendor/makemeahanzi"

# Stands for a component the dictionary couldn't identify
MISSING_MARKER = "？"


def load_dictionary(path):
    # No fallback for a missing dictionary: leaving one out would silently drop data for every user
    with open(path, encoding="utf-8") as f:
        entries = [json.loads(line) for line in f if line.strip()]
    return {entry["character"]: entry for entry in entries}


def is_han(character):
    code = ord(character)
    return 0x2E80 <= code <= 0x2FDF or 0x3400 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or code >= 0x20000


def components(entry):
    """
    The leaves of the decomposition, without the operators (⿰, ⿱...) that describe the layout. A few
    AnimCJK entries also carry stroke counts ("丨1㇇1"), which are below the CJK blocks
    """
    return "".join(c for c in entry.get("decomposition") or ""
                   if ord(c) >= 0x2E80 and not 0x2FF0 <= ord(c) <= 0x2FFF and c != MISSING_MARKER)


def is_complete(entry):
    decomposition = entry.get("decomposition")
    return bool(decomposition) and MISSING_MARKER not in decomposition


def radical(entry):
    # AnimCJK spells a radical that is a variant of another one as "亻 (人)"
    return (entry.get("radical") or "").split(" ")[0]


def short_gloss(definition):
    # The first sense only: this ends up as a caption under a single component
    return re.split(r"[;,(]", definition)[0].strip()


def build(names, animcjk_dir=ANIMCJK_DIR, makemeahanzi_dir=MAKEMEAHANZI_DIR, output_dir=OUTPUT_DIR):
    """
    Writes the component data for the given character names (as they are spelled in data/, with the
    variant postfix) and returns the name of the file
    """
    makemeahanzi = load_dictionary(os.path.join(makemeahanzi_dir, "dictionary.txt"))
    zh_hans, zh_hant, ja, ko = (
        load_dictionary(os.path.join(animcjk_dir, f"dictionary{name}.txt"))
        for name in ("ZhHans", "ZhHant", "Ja", "Ko"))
    dictionaries = (makemeahanzi, zh_hans, zh_hant, ja, ko)
    variants = {"-jp": ja, "-ko": ko}

    def describe(character, entry, etymology):
        result = {}
        # A picture of a thing has no parts, although the dictionaries split its drawing into lookalikes
        # (木, a tree, into 十 and 八). The same goes for a radical whose origin isn't recorded
        kind = etymology.get("type")
        atomic = kind == "pictographic" or (kind is None and radical(entry) == character)
        if components(entry) and not atomic:
            result["c"] = components(entry)
        if radical(entry):
            result["r"] = radical(entry)
        if kind == "pictophonetic":
            # The hint of these is only a gloss of the semantic component
            if etymology.get("semantic"):
                result["s"] = etymology["semantic"]
            if etymology.get("phonetic"):
                result["p"] = etymology["phonetic"]
        elif etymology.get("hint"):
            result["h"] = etymology["hint"]
        return result

    def etymology_of(character):
        return makemeahanzi.get(character, {}).get("etymology") or {}

    chars = {}
    for name in names:
        if len(name) != 1 or not is_han(name):
            continue
        # The dictionaries list the compatibility ideographs (U+F900 and up) and the Kangxi radicals under
        # the regular character they duplicate
        character = name if any(name in d for d in dictionaries) else unicodedata.normalize("NFKC", name)
        entries = [d[character] for d in dictionaries if character in d]
        if not entries:
            continue
        entry = next((e for e in entries if is_complete(e)), entries[0])
        chars[name] = describe(character, entry, etymology_of(character))

    for name in names:
        character, postfix = name[:-3], name[-3:]
        entry = variants.get(postfix, {}).get(character)
        if entry is None or not is_complete(entry):
            continue
        described = describe(character, entry, etymology_of(character))
        if described.get("c") != chars.get(character, {}).get("c"):
            chars[name] = described

    used = {c for entry in chars.values() for c in entry.get("c", "") + entry.get("r", "")}
    gloss = {}
    for component in sorted(used):
        definitions = (d[component].get("definition") for d in dictionaries if component in d)
        for definition in definitions:
            # "CJK radical ..." and "CJK stroke ..." name the code point rather than what it means
            if definition and not definition.startswith("CJK ") and short_gloss(definition):
                gloss[component] = short_gloss(definition)
                break

    content = json.dumps({"chars": chars, "gloss": gloss},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    filename = hashlib.sha256(content).hexdigest() + ".json"

    os.makedirs(output_dir, exist_ok=True)
    for old in os.listdir(output_dir):
        if old.endswith(".json") and old != filename:
            os.remove(os.path.join(output_dir, old))
    with open(os.path.join(output_dir, filename), "wb") as f:
        f.write(content)
    return filename
