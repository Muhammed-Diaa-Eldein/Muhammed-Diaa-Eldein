#!/usr/bin/env python3
"""Checks of the app module that need no Android SDK.

    python3 tools/check_app.py

  1. every XML file under app/src/main is well formed;
  2. English and Arabic have the same texts, with the same placeholders (%1$s, %2$d ...),
     apostrophes are escaped the way Android wants, and there is no stray % sign;
  3. every text, picture and colour the Kotlin code or an XML file refers to exists,
     and texts nobody uses are listed;
  4. the classes named in the manifest exist.

It does not replace a build: it catches the mistakes that are easy to make while editing
texts and resources. Exit code 0 means nothing was found.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "src", "main")
RES = os.path.join(ROOT, "res")
problems, notes = [], []


def walk(top, ending):
    for folder, _, names in os.walk(top):
        for name in sorted(names):
            if name.endswith(ending):
                yield os.path.join(folder, name)


def rel(path):
    return os.path.relpath(path, os.path.join(ROOT, "..", "..", ".."))


# 1. well-formed XML
trees = {}
for path in walk(ROOT, ".xml"):
    try:
        trees[path] = ET.parse(path)
    except ET.ParseError as err:
        problems.append("%s is not well-formed XML: %s" % (rel(path), err))

# What exists.
have = {}                                           # kind -> set of names
for folder in sorted(os.listdir(RES)):
    kind = folder.split("-")[0]
    for name in sorted(os.listdir(os.path.join(RES, folder))):
        path = os.path.join(RES, folder, name)
        if kind == "values":
            if path in trees:
                for el in trees[path].getroot():
                    if el.tag in ("string", "color", "style", "dimen", "plurals"):
                        have.setdefault(el.tag, set()).add(el.get("name"))
        else:
            have.setdefault(kind, set()).add(os.path.splitext(name)[0])


# 2. the two languages
def strings(folder):
    path = os.path.join(RES, folder, "strings.xml")
    raw = open(path, encoding="utf-8").read()
    out = {}
    for el in ET.parse(path).getroot():
        if el.tag == "string":
            out[el.get("name")] = el.text or ""
    return out, raw


english, english_raw = strings("values")
arabic, arabic_raw = strings("values-ar")
for name in sorted(set(english) - set(arabic)):
    problems.append("text '%s' has no Arabic" % name)
for name in sorted(set(arabic) - set(english)):
    problems.append("text '%s' is in Arabic only" % name)
PLACE = re.compile(r"%(\d+)\$[sd]")
for name in sorted(set(english) & set(arabic)):
    a, b = sorted(PLACE.findall(english[name])), sorted(PLACE.findall(arabic[name]))
    if a != b:
        problems.append("text '%s': placeholders differ between English %s and Arabic %s" % (name, a, b))
for label, table in (("values", english), ("values-ar", arabic)):
    for name, text in sorted(table.items()):
        if re.search(r"(?<!\\)'", text):
            problems.append("%s/strings.xml '%s': an apostrophe must be written \\'" % (label, name))
        if re.search(r'(?<!\\)"', text):
            problems.append('%s/strings.xml \'%s\': a double quote must be written \\"' % (label, name))
        rest = PLACE.sub("", text).replace("%%", "")
        if "%" in rest:
            problems.append("%s/strings.xml '%s': a % sign that is neither %%1$s-style nor %%%%" % (label, name))
        if PLACE.search(text) is None and "%%" in text:
            problems.append("%s/strings.xml '%s': %%%% without a placeholder shows two percent signs" % (label, name))
        if text.startswith(("@", "?")):
            problems.append("%s/strings.xml '%s': starts with %s, which Android reads as a reference" % (label, name, text[0]))
        if text != text.strip():
            problems.append("%s/strings.xml '%s': space at the start or end is dropped by Android" % (label, name))
        # Invisible direction marks sneak in with copy and paste and make texts look scrambled.
        if re.search("[\u200e\u200f\u202a-\u202e\u2066-\u2069]", text):
            problems.append("%s/strings.xml '%s': contains an invisible text-direction character" % (label, name))

# 3. references
used = {}
kotlin = list(walk(os.path.join(ROOT, "kotlin"), ".kt"))
for path in kotlin:
    text = open(path, encoding="utf-8").read()
    for kind, name in re.findall(r"\bR\.(string|drawable|color|mipmap|style|xml)\.([A-Za-z0-9_]+)", text):
        used.setdefault(kind, set()).add(name)
        if name not in {n.replace(".", "_") for n in have.get(kind, ())}:
            problems.append("%s uses R.%s.%s, which does not exist" % (rel(path), kind, name))
for path in trees:
    text = open(path, encoding="utf-8").read()
    for kind, name in re.findall(r"@(string|drawable|color|mipmap|style|xml)/([A-Za-z0-9_.]+)", text):
        used.setdefault(kind, set()).add(name.replace(".", "_"))
        if name not in have.get(kind, ()):
            problems.append("%s refers to @%s/%s, which does not exist" % (rel(path), kind, name))
for name in sorted(set(english) - used.get("string", set())):
    notes.append("text '%s' is not used anywhere" % name)

# 4. the manifest
manifest = os.path.join(ROOT, "AndroidManifest.xml")
if manifest in trees:
    package = "com.mantistours.field"
    ns = "{http://schemas.android.com/apk/res/android}"
    for el in trees[manifest].getroot().iter():
        if el.tag in ("application", "activity", "service", "receiver", "provider"):
            name = el.get(ns + "name")
            if name and name.startswith("."):
                path = os.path.join(ROOT, "kotlin", *(package + name).split(".")) + ".kt"
                if not os.path.isfile(path):
                    problems.append("AndroidManifest.xml names %s, but %s does not exist" % (name, rel(path)))

print("%d XML files, %d Kotlin files, %d texts in each language" % (len(trees), len(kotlin), len(english)))
for line in notes:
    print("note:    " + line)
for line in problems:
    print("PROBLEM: " + line)
print("nothing found" if not problems else "%d problems" % len(problems))
sys.exit(1 if problems else 0)
