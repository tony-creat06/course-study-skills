#!/usr/bin/env python3
"""Check student Markdown or HTML without changing the source.

Use --syntax-only for legacy source diagnostics that mask code spans and fences.
Use --chat-math for a math-capable draft or Markdown. No mode renders formulas or verifies mathematical correctness.
"""
import argparse
import importlib.util
import json
from pathlib import Path

_MATH_PATH = Path(__file__).resolve().parents[2] / 'study-planner' / 'scripts' / 'math_text.py'
_MATH_SPEC = importlib.util.spec_from_file_location('teaching_math_text', _MATH_PATH)
math_text = importlib.util.module_from_spec(_MATH_SPEC)
_MATH_SPEC.loader.exec_module(math_text)


def check(source):
    return math_text.scan_markdown_math(source, legacy=True)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--student', action='store_true', default=True,
                       help='Require readable final output, including in code and HTML (default)')
    modes.add_argument('--syntax-only', action='store_false', dest='student',
                       help='Diagnose legacy Markdown source, allowing delimited TeX')
    modes.add_argument('--chat-math', action='store_true',
                       help='Check a math-capable draft, retaining strict code and outside-math checks')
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
            elif args.chat_math:
                issues = math_text.markdown_math_issues(source, chat=True)
            else:
                issues = math_text.student_issues(source) if args.student else check(source)
            failed |= any(issue['severity'] == 'error' for issue in issues)
            results.append({'path': filename, 'issues': issues})
        except (OSError, ValueError) as exc:
            failed = True
            results.append({'path': filename, 'read_error': str(exc)})
    scope = 'student presentation' if args.student else 'text syntax only; inspect warnings; no source changes'
    print(json.dumps({'files': results, 'scope': 'math-capable draft' if args.chat_math else scope},
                     ensure_ascii=False, indent=2))
    raise SystemExit(2 if failed else 0)


if __name__ == '__main__':
    main()
