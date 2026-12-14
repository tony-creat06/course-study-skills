#!/usr/bin/env python3
"""Optionally convert the formulas of one Markdown lesson to checked native note fragments."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import render_notes as notes

math_text = notes.fragments.math_text


def native_fragment(node):
    # Pandoc wraps the presentation tree and a raw TeX annotation in semantics.
    for element in node.iter():
        element.tag = element.tag.rsplit('}', 1)[-1]
        if (element.tag == 'mstyle' and set(element.attrib) == {'displaystyle'}
                and element.get('displaystyle') in {'true', 'false'}):
            # The offline subset uses the enclosing style for compact/display fractions.
            element.tag = 'mrow'
            element.attrib.clear()
        if element.tag == 'menclose' and element.attrib == {'notation': 'box'}:
            # A box is decorative. Other enclosures may carry mathematical meaning.
            element.tag = 'mrow'
            element.attrib.clear()
        if element.tag == 'mtd':
            element.attrib.pop('style', None)  # generated table padding, keep columnalign
    if node.tag != 'math' or len(node) != 1 or node[0].tag != 'semantics':
        raise ValueError('Unexpected conversion result')
    semantics = node[0]
    if len(semantics) != 2 or semantics[1].tag != 'annotation':
        raise ValueError('Expected one presentation tree per formula')
    node[0] = semantics[0]
    node.tail = None
    math_text.validate_math(node)
    markup = ET.tostring(node, encoding='unicode')
    notes.fragment(markup, Path.cwd())  # Validate without adding renderer layout wrappers.
    return markup


def convert(source):
    issues, spans = math_text.scan_markdown_math(source)
    if issues:
        raise ValueError(f"Invalid lesson math at line {issues[0]['line']}: {issues[0]['message']}")
    if not spans:
        return []
    pandoc = shutil.which('pandoc')
    if not pandoc:
        raise ValueError('Pandoc unavailable. Prepare and verify native MathML manually.')
    # Send only the selected formulas, never the lesson text or a source filename.
    data = '\n\n'.join(source[a:b] for a, b in spans)
    proc = subprocess.run([pandoc, '--sandbox', '--fail-if-warnings', '-f', 'markdown+tex_math_dollars',
                           '-t', 'html5', '--mathml'], input=data, text=True, encoding='utf-8',
                          capture_output=True, timeout=30)
    if proc.returncode:
        raise ValueError('Pandoc could not convert every formula. Check the source or prepare MathML manually.')
    tree = ET.fromstring('<body>' + proc.stdout + '</body>')
    if len(tree) != len(spans):
        raise ValueError('Formula count changed. Inspect the lesson before compiling.')
    result = []
    for paragraph, (start, end) in zip(tree, spans):
        display = 'block' if source.startswith('$$', start) else 'inline'
        if (paragraph.tag != 'p' or len(paragraph) != 1 or (paragraph.text or '').strip()
                or (paragraph[0].tail or '').strip() or paragraph[0].get('display') != display):
            raise ValueError('Unconverted or unexpected content in a math paragraph')
        result.append(dict(line=source.count('\n', 0, start) + 1, start=start, end=end,
                           mathml=native_fragment(paragraph[0])))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('lesson', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(convert(args.lesson.read_text(encoding='utf-8')), ensure_ascii=False))
    except (ET.ParseError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, str(exc) + '\n')
