#!/usr/bin/env python3
"""Check student Markdown or HTML without changing the source.

Use --syntax-only for legacy source diagnostics that mask code spans and fences.
Neither mode renders formulas or verifies mathematical correctness.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re

TOKENS = re.compile(r'\$\$|\$|\\[()[\]]')
BARE_COMMAND = re.compile(r'(?<![\\\w])(?:mathrm|mathbf|mathit|mathbb|mathcal|operatorname|frac|sqrt)\s*\{')
PLAIN_TEX = re.compile(r'\\(?:frac|sqrt|partial|hbar|psi|omega|lambda|alpha|beta|theta|sum|int|mathrm|mathbf|operatorname)(?![A-Za-z])')
SUITE_SKILL = re.compile(r'(?:study-planner|course-study|exam-analysis|practice-builder|study-notes)(?![A-Za-z0-9_-])')
# The course suite shares dollar classification with both HTML renderers.
_MATH_PATH = Path(__file__).resolve().parents[2] / 'study-planner' / 'scripts' / 'math_text.py'
_MATH_SPEC = importlib.util.spec_from_file_location('teaching_math_text', _MATH_PATH)
math_text = importlib.util.module_from_spec(_MATH_SPEC)
_MATH_SPEC.loader.exec_module(math_text)


def blank(value):
    return ''.join('\n' if c == '\n' else ' ' for c in value)


def _mask_inline_code_line(line):
    """Mask CommonMark inline code spans without misaligning nested backtick runs."""
    out = list(line)
    i = 0
    n = len(line)
    while i < n:
        if line[i] != '`':
            i += 1
            continue
        start = i
        while i < n and line[i] == '`':
            i += 1
        tick_len = i - start
        j = i
        closed = False
        while j < n:
            if line[j] != '`':
                j += 1
                continue
            run_start = j
            while j < n and line[j] == '`':
                j += 1
            if j - run_start == tick_len:
                for k in range(start, j):
                    if out[k] != '\n':
                        out[k] = ' '
                i = j
                closed = True
                break
        if not closed:
            continue
    return ''.join(out)


def mask_code(source):
    lines, fence = [], None
    for line in source.splitlines(keepends=True):
        stripped = line.strip()
        match = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
        if fence:
            lines.append(blank(line))
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and stripped.strip(fence[0]) == '':
                fence = None
        elif match and (match[1][0] != '`' or '`' not in line[match.end():]):
            fence = match[1]
            lines.append(blank(line))
        else:
            lines.append(_mask_inline_code_line(line))
    return ''.join(lines)


def check(source):
    text, issues, spans = mask_code(source), [], []

    def report(position, kind, message, severity='error'):
        line = text.count('\n', 0, position) + 1
        column = position - text.rfind('\n', 0, position)
        issues.append({'line': line, 'column': column, 'kind': kind,
                       'severity': severity, 'message': message})

    active = None
    closing = {'$': '$', '$$': '$$', r'\(': r'\)', r'\[': r'\]'}
    pos = 0
    while True:
        token = TOKENS.search(text, pos)
        if token is None:
            break
        if math_text._escaped(text, token.start()):
            # Advance only past the escaped leading character (e.g. "\$$x$" skips "\$" and still reads "$x$").
            pos = token.start() + 1
            continue
        pos = token.end()
        value = token[0]
        if active:
            start, opener, content_start = active
            if value == closing[opener]:
                spans.append((start, token.end()))
                body = text[content_start:token.start()]
                for bare in BARE_COMMAND.finditer(body):
                    report(content_start + bare.start(), 'missing-backslash',
                           'Possible missing backslash before a TeX command; check the original formula.')
                braces = []
                for brace in re.finditer(r'[{}]', body):
                    if math_text._escaped(body, brace.start()):
                        continue
                    if brace[0] == '{':
                        braces.append(brace.start())
                    elif braces:
                        braces.pop()
                    else:
                        report(content_start + brace.start(), 'unbalanced-brace', 'Unmatched closing math brace.')
                for position in braces:
                    report(content_start + position, 'unbalanced-brace', 'Unclosed math brace.')
                active = None
            elif value in {r'\)', r'\]'}:
                report(token.start(), 'delimiter', 'Math closing delimiter does not match its opening delimiter.')
            elif value in {'$', '$$', r'\(', r'\['}:
                report(token.start(), 'delimiter', 'Nested or mismatched math delimiter inside active math span.')
        elif value in closing:
            rest = text[token.end():].split('\n', 1)[0]
            # Suite skill invocations ($study-planner, $course-study, ...) are command text.
            if value == '$' and SUITE_SKILL.match(rest):
                continue
            # Classify each price locally, including multiple prices on one line.
            if value == '$' and math_text.is_currency_dollar(text, token.start()):
                continue
            active = (token.start(), value, token.end())
        else:
            report(token.start(), 'delimiter', 'Math closing delimiter has no opening delimiter.')
    if active:
        report(active[0], 'delimiter', 'Unclosed math delimiter.')
        spans.append((active[0], len(text)))
    outside = list(text)
    for start, end in spans:
        outside[start:end] = blank(text[start:end])
    outside_text = math_text._WINDOWS_PATH.sub(lambda m: blank(m.group(0)), ''.join(outside))
    for command in PLAIN_TEX.finditer(outside_text):
        if math_text._escaped(outside_text, command.start()):
            continue
        report(command.start(), 'outside-math', 'TeX command outside a math delimiter; inspect presentation.', 'warning')
    return sorted(issues, key=lambda x: (x['line'], x['column']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--student', action='store_true', default=True,
                       help='Require readable final output, including in code and HTML (default)')
    modes.add_argument('--syntax-only', action='store_false', dest='student',
                       help='Diagnose legacy Markdown source, allowing delimited TeX')
    parser.add_argument('files', nargs='+', help='UTF-8 Markdown, HTML or saved draft replies')
    args = parser.parse_args()
    results, failed = [], False
    for filename in args.files:
        try:
            path = Path(filename)
            source = path.read_text(encoding='utf-8')
            if args.student and path.suffix.lower() in {'.html', '.htm'}:
                page = math_text.StudentPage()
                try:
                    page.feed(source)
                    page.close()
                    issues = []
                except ValueError as exc:
                    line, column = page.getpos()
                    issues = [{'line': line, 'column': column + 1, 'kind': 'invalid-html-math',
                               'severity': 'error', 'message': str(exc)}]
            else:
                issues = math_text.student_issues(source) if args.student else check(source)
            failed |= any(issue['severity'] == 'error' for issue in issues)
            results.append({'path': filename, 'issues': issues})
        except (OSError, ValueError) as exc:
            failed = True
            results.append({'path': filename, 'read_error': str(exc)})
    print(json.dumps({'files': results, 'scope': 'student presentation' if args.student else 'text syntax only; inspect warnings; no source changes'}, ensure_ascii=False, indent=2))
    raise SystemExit(2 if failed else 0)


if __name__ == '__main__':
    main()
