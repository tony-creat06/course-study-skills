#!/usr/bin/env python3
"""Render completed-question records as an offline HTML document with native MathML."""
import argparse
import base64
import hashlib
import importlib.util
from html import escape
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

ASSETS = Path(__file__).resolve().parents[1] / 'assets'

ATTEMPTS = {'independent_correct': '独立完成且正确', 'independent_incorrect': '独立尝试后需订正',
            'hinted': '本题使用过提示（结果见复盘）', 'partial': '部分完成', 'shown_solution': '已查看完整解析'}
ASSISTANCE = {'none': '本次未获关键提示', 'hint': '本次使用提示',
              'solution': '本次已展示解析', 'mixed': '各小问帮助条件不同', 'unknown': '帮助条件未知'}
OUTCOMES = {'correct': '正确完成', 'incorrect': '作答有误', 'partial': '部分完成',
            'not_attempted': '未独立尝试', 'mixed': '各小问结果不同'}
HTML_TAGS = {'p', 'br', 'ul', 'ol', 'li', 'strong', 'em', 'b', 'i', 'h3', 'h4',
             'table', 'thead', 'tbody', 'tr', 'td', 'th', 'code', 'pre', 'blockquote', 'span', 'div', 'img', 'a'}
MATH_TAGS = {'math', 'mrow', 'mi', 'mn', 'mo', 'mfrac', 'msup', 'msub', 'msubsup', 'msqrt', 'mroot',
             'mtext', 'mspace', 'mover', 'munder', 'munderover', 'mmultiscripts', 'mprescripts', 'none',
             'mtable', 'mtr', 'mtd', 'mpadded', 'mphantom'}
MATH_ATTRS = {'display', 'mathvariant', 'stretchy', 'symmetric', 'fence', 'separator', 'separators',
              'accent', 'accentunder', 'columnalign', 'rowalign', 'columnspacing', 'rowspacing', 'notation',
              'minsize', 'maxsize', 'linethickness', 'lspace', 'rspace', 'width', 'height', 'depth', 'open', 'close'}
HTML_ATTRS = {'img': {'src', 'alt', 'width', 'height'}, 'a': {'href', 'title'},
              'td': {'colspan', 'rowspan'}, 'th': {'colspan', 'rowspan', 'scope'}}
VOID = {'br', 'img'}
RAW_TEX = re.compile(
    r'(?<![:\\])\\(?:frac|dfrac|tfrac|cfrac|sqrt|begin|end|partial|hbar|nabla|ell|'
    r'alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|iota|kappa|'
    r'lambda|mu|nu|xi|pi|varpi|rho|varrho|sigma|varsigma|tau|upsilon|phi|varphi|chi|psi|omega|'
    r'Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega|'
    r'int|iint|iiint|oint|sum|prod|coprod|lim|sup|inf|infty|sin|cos|tan|cot|sec|csc|'
    r'arcsin|arccos|arctan|sinh|cosh|tanh|exp|log|ln|det|dim|ker|deg|gcd|Pr|binom|choose|'
    r'left|right|big|Big|bigg|Bigg|cdot|cdots|ldots|vdots|ddots|times|div|pm|mp|'
    r'leq|le|geq|ge|neq|ne|approx|equiv|sim|simeq|cong|propto|ll|gg|'
    r'forall|exists|in|notin|subset|subseteq|supset|supseteq|cup|cap|setminus|emptyset|'
    r'rightarrow|leftarrow|leftrightarrow|Rightarrow|Leftarrow|Leftrightarrow|mapsto|to|implies|iff|'
    r'ket|bra|braket|langle|rangle|dagger|perp|parallel|angle|circ|oplus|otimes|star|ast|'
    r'vec|hat|widehat|bar|overline|underline|tilde|widetilde|dot|ddot|overbrace|underbrace|'
    r'text|textrm|textbf|textit|mathrm|mathbf|mathit|mathbb|mathcal|mathfrak|mathscr|mathsf|mathtt|boldsymbol|bm|operatorname)(?![A-Za-z])'
    r'|\\[()\[\]]')
_WINDOWS_PATH = re.compile(r'\b[A-Za-z]:\\[^\s<>]+')
_SHELL_ENV_VAR = re.compile(r'(?<!\\)\$[A-Z][A-Z0-9_]{1,}\b')
_SUITE_SKILL = re.compile(r'(?<!\\)\$(?:study-planner|course-study|exam-analysis|practice-builder|study-notes)(?![A-Za-z0-9_-])')
_STRICT_SUBSUP = re.compile(r'[_^]\{')


def _find_raw_math_token(value, *, strict=False, in_code=False):
    """Return the first raw LaTeX/math token found in value, or None if clean."""
    inspected = _WINDOWS_PATH.sub('', value or '')
    if in_code:
        inspected = _SHELL_ENV_VAR.sub('', inspected)
    inspected = _SUITE_SKILL.sub('', inspected)
    m = RAW_TEX.search(inspected)
    if m:
        return m.group(0)
    if strict:
        m2 = _STRICT_SUBSUP.search(inspected)
        if m2:
            return m2.group(0)
    if math_text.has_math_dollars(inspected):
        idx = inspected.find('$')
        return inspected[max(0, idx - 6):idx + 18].strip() or '$'
    return None


def has_raw_math(value, *, strict=True, in_code=False):
    return _find_raw_math_token(value, strict=strict, in_code=in_code) is not None


def evidence_label(item):
    """Display observed help and outcome separately; keep old records readable."""
    if 'evidence' not in item:
        if item.get('attempt') not in ATTEMPTS:
            raise ValueError('Do not include future/unattempted questions')
        return ATTEMPTS[item['attempt']]
    if 'attempt' in item:
        raise ValueError('Use evidence or legacy attempt, not both')
    evidence = item['evidence']
    fields = {'assistance', 'outcome', 'reproduction', 'delayed'}
    if not isinstance(evidence, dict) or set(evidence) - fields:
        raise ValueError('Unsupported evidence fields')
    help_used, outcome = evidence.get('assistance'), evidence.get('outcome')
    if not isinstance(help_used, str) or help_used not in ASSISTANCE:
        raise ValueError('Evidence requires an observed assistance condition')
    if not isinstance(outcome, str) or outcome not in OUTCOMES:
        raise ValueError('Evidence requires an observed outcome')
    for key in ('reproduction', 'delayed'):
        if evidence.get(key) is not None and not isinstance(evidence[key], bool):
            raise ValueError(key + ' must be true, false, or null')
    if outcome == 'not_attempted' and help_used not in {'solution', 'mixed'}:
        raise ValueError('Do not include future/unattempted questions without a shown solution')
    if outcome == 'not_attempted' and evidence.get('reproduction'):
        raise ValueError('Reproduction requires an actual attempt')
    if (help_used == 'mixed' or outcome == 'mixed') and not item.get('personal_review', '').strip():
        raise ValueError('Mixed evidence requires per-part conditions in personal_review')
    labels = [OUTCOMES[outcome], ASSISTANCE[help_used]]
    if evidence.get('reproduction'):
        labels.append('已见解法后的再现')
    if evidence.get('delayed'):
        labels.append('隔时回访')
    return ' · '.join(labels)


IMAGE_SPEC = importlib.util.spec_from_file_location('review_passive_images', Path(__file__).with_name('passive_images.py'))
images = importlib.util.module_from_spec(IMAGE_SPEC)
IMAGE_SPEC.loader.exec_module(images)
image_data = images.image_data
MATH_SPEC = importlib.util.spec_from_file_location('review_math_text', Path(__file__).with_name('math_text.py'))
math_text = importlib.util.module_from_spec(MATH_SPEC)
MATH_SPEC.loader.exec_module(math_text)


def local_tag(tag):
    if tag.startswith('{http://www.w3.org/1998/Math/MathML}'):
        return tag.split('}', 1)[1]
    if '}' in tag or ':' in tag:
        raise ValueError('Unsupported XML namespace')
    return tag


def render_fragment(fragment, base, *, html_tags=None, html_attrs=None, math_attrs=None,
                    image_loader=None, strict_code_math=False, check_mo_form=False,
                    forbid_links=False, label=None):
    where = (' in ' + label) if label else ''
    if not isinstance(fragment, str) or not fragment.strip():
        raise ValueError('Question and solution fragments must be nonempty' + where)
    try:
        wrapper = ET.fromstring('<fragment>' + fragment + '</fragment>')
    except ET.ParseError as exc:
        raise ValueError('Use well-formed fragments' + where + ': close tags, <br/>, escape ampersands') from exc
    if not ''.join(wrapper.itertext()).strip() and not any(local_tag(n.tag) == 'img' for n in wrapper.iter()):
        raise ValueError('Question/solution fragment has no visible content' + where)

    active_html_tags = HTML_TAGS if html_tags is None else html_tags
    active_html_attrs = HTML_ATTRS if html_attrs is None else html_attrs
    active_math_attrs = MATH_ATTRS if math_attrs is None else math_attrs
    active_image_loader = image_data if image_loader is None else image_loader

    def text_node(value, code=False):
        if not code:
            tok = _find_raw_math_token(value, strict=strict_code_math, in_code=False)
            if tok:
                raise ValueError('Raw LaTeX detected' + where + ' (near ' + repr(tok) + '): typeset it with MathML')
        elif strict_code_math:
            tok = _find_raw_math_token(value, strict=True, in_code=True)
            if tok:
                raise ValueError('Raw LaTeX detected, including code blocks' + where + ' (near ' + repr(tok) + '); use MathML')
        return escape(value or '')

    def node(element, in_math=False, in_code=False):
        tag = local_tag(element.tag)
        math_mode = in_math or tag == 'math'
        code_mode = in_code or tag in {'code', 'pre'}
        if (math_mode and tag not in MATH_TAGS) or (not math_mode and tag not in active_html_tags):
            raise ValueError('Unsupported element' + where + ': ' + tag)
        if tag in MATH_TAGS and not math_mode:
            raise ValueError('MathML elements must be inside <math>' + where)
        if forbid_links and tag == 'a':
            raise ValueError('Interactive <a> links are not allowed inside option buttons' + where)
        allowed = active_math_attrs if math_mode else active_html_attrs.get(tag, set())
        attrs = {}
        for key, value in element.attrib.items():
            if key not in allowed:
                raise ValueError('Unsupported attribute' + where + ': ' + key)
            if check_mo_form and key == 'form' and (tag != 'mo' or value not in {'prefix', 'infix', 'postfix'}):
                raise ValueError('MathML form is limited to prefix/infix/postfix on mo' + where)
            attrs[key] = value
        if tag == 'math':
            attrs['xmlns'] = 'http://www.w3.org/1998/Math/MathML'
        if tag == 'img':
            if not attrs.get('src') or not attrs.get('alt', '').strip():
                raise ValueError('Images require src and meaningful alt text' + where)
            attrs['src'] = active_image_loader(attrs['src'], base)
        if tag == 'a':
            address = attrs.get('href', '')
            if urlsplit(address).scheme not in {'https', 'http'}:
                raise ValueError('Source links must use http(s)' + where)
            attrs['rel'] = 'noopener noreferrer'
        attr_text = ''.join(' ' + key + '="' + escape(value, quote=True) + '"' for key, value in attrs.items())
        if tag in VOID:
            if len(element) or (element.text or '').strip():
                raise ValueError('Void elements cannot contain children' + where)
            return '<' + tag + attr_text + '>'
        inner = text_node(element.text, code_mode)
        for child in element:
            inner += node(child, math_mode, code_mode) + text_node(child.tail, code_mode)
        rendered = '<' + tag + attr_text + '>' + inner + '</' + tag + '>'
        if tag == 'math' and attrs.get('display') == 'block':
            return '<div class="equation">' + rendered + '</div>'
        return rendered

    result = text_node(wrapper.text)
    for child in wrapper:
        result += node(child) + text_node(child.tail)
    return result


def evidence_meta(item):
    """Return raw (assistance, outcome) tokens for client-side filtering without changing display contracts."""
    if 'evidence' in item:
        ev = item['evidence']
        return ev.get('assistance', 'unknown'), ev.get('outcome', 'unknown')
    legacy = {
        'independent_correct': ('none', 'correct'),
        'independent_incorrect': ('none', 'incorrect'),
        'hinted': ('hint', 'unknown'),
        'partial': ('unknown', 'partial'),
        'shown_solution': ('solution', 'not_attempted'),
    }
    return legacy.get(item.get('attempt'), ('unknown', 'unknown'))


def _check_plain_text(value, label):
    tok = _find_raw_math_token(value, strict=False, in_code=False)
    if tok:
        raise ValueError('Raw LaTeX in ' + label + ' (near ' + repr(tok) + '); typeset formulas with MathML or plain Unicode')


def render(data, base):
    if not isinstance(data, dict):
        raise ValueError('Review input must be a JSON object')
    for key in ('course', 'unit'):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError('course and unit are required')
        _check_plain_text(data[key], key)
    raw_notice = data.get('notice', '记录中的“已看解析”“提示后完成”与独立完成分别保留。')
    if not isinstance(raw_notice, str):
        raise ValueError('notice must be text')
    _check_plain_text(raw_notice, 'notice')
    items = data.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('items must contain actually attempted questions')
    msg_icon = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>'
    seen, cards, toc = set(), [], []
    for idx, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError('Each review item must be an object')
        for key in ('id', 'title', 'source', 'personal_review'):
            if not isinstance(item.get(key), str) or (key != 'personal_review' and not item[key].strip()):
                raise ValueError('Missing item field: ' + key)
        if item['id'] in seen:
            raise ValueError('Duplicate question id')
        seen.add(item['id'])
        _check_plain_text(item['title'], item['id'] + '.title')
        _check_plain_text(item['source'], item['id'] + '.source')
        _check_plain_text(item['personal_review'], item['id'] + '.personal_review')
        label = evidence_label(item)
        assistance, outcome = evidence_meta(item)
        repro = bool(item.get('evidence', {}).get('reproduction'))
        anchor = 'rev-' + hashlib.sha256(item['id'].encode('utf-8')).hexdigest()[:14]
        question = render_fragment(item.get('question_html'), base, label=item['id'] + '.question_html')
        solution = render_fragment(item.get('solution_html'), base, label=item['id'] + '.solution_html')
        item_ver = hashlib.sha256(
            json.dumps({'q': question, 's': solution}, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
        ).hexdigest()[:12]
        personal = item['personal_review'].strip()
        toc.append('<li><a href="#' + anchor + '">' + str(idx) + '. ' + escape(item['title']) + '</a></li>')
        card = (
            '<article id="' + anchor + '"'
            ' data-item-id="' + escape(item['id'], quote=True) + '"'
            ' data-item-version="' + item_ver + '"'
            ' data-title="' + escape(item['title'], quote=True) + '"'
            ' data-source="' + escape(item['source'], quote=True) + '"'
            ' data-outcome="' + escape(outcome, quote=True) + '"'
            ' data-assistance="' + escape(assistance, quote=True) + '"'
            + (' data-reproduction="true"' if repro else '')
            + '>'
        )
        card += '<h2>' + escape(item['title']) + '</h2><span class="badge">' + escape(label) + '</span>'
        card += '<p class="source">来源：' + escape(item['source']) + '</p><section><h3>完整题目</h3>' + question + '</section>'
        card += '<div class="blind-cover" data-blind-cover hidden><button type="button" class="reveal-btn" data-reveal-solution aria-expanded="false">展开核对解析与复盘</button></div>'
        card += '<section class="solution"><h3>完整解析</h3>' + solution
        card += (
            '<div class="solution-actions">'
            '<button type="button" class="util-btn blind-check-btn" data-blind-check aria-pressed="false" hidden>标为本轮重做已过</button>'
            '<button type="button" class="util-btn tutor-ask-btn" data-review-tutor-prompt>' + msg_icon + '<span>复制追问给 AI 教师</span></button>'
            '</div>'
            '<textarea class="tutor-fallback" data-review-tutor-fallback rows="3" readonly hidden aria-label="可复制给 AI 教师的追问提示词"></textarea>'
            '</section>'
        )
        if personal:
            card += '<aside class="personal"><strong>本题复盘</strong>\n' + escape(personal) + '</aside>'
        cards.append(card + '</article>')
    title = escape(data['course'] + ' · ' + data['unit'])
    notice = escape(raw_notice)
    storage_key = 'review-studio-' + hashlib.sha256((data['course'] + '::' + data['unit']).encode('utf-8')).hexdigest()[:16]
    css = (ASSETS / 'review.css').read_text(encoding='utf-8')
    script = (ASSETS / 'review.js').read_text(encoding='utf-8')
    script_hash = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode()
    csp = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'sha256-" + script_hash + "'; base-uri 'none'; form-action 'none'"
    sun_icon = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
    print_icon = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>'
    toolbar = (
        '<div class="review-toolbar">'
        '<div class="segmented" role="group" aria-label="按作答情况筛选">'
        '<button type="button" class="seg-btn" data-review-filter="all" aria-pressed="true">全部</button>'
        '<button type="button" class="seg-btn" data-review-filter="needs-work" aria-pressed="false">需订正 / 部分</button>'
        '<button type="button" class="seg-btn" data-review-filter="assisted" aria-pressed="false">曾用提示 / 解析</button>'
        '<button type="button" class="seg-btn" data-review-filter="independent" aria-pressed="false">无提示正确</button>'
        '</div>'
        '<div class="toolbar-utilities">'
        '<button type="button" class="util-btn" id="blind-mode-toggle" aria-pressed="false"><span>遮住解析重做</span></button>'
        '<button type="button" class="util-btn" id="blind-export-btn" hidden>复制重做摘要</button>'
        '<button type="button" class="util-btn" id="blind-reset-btn" hidden>清除重做标记</button>'
        '<button type="button" class="util-btn" id="theme-toggle" aria-pressed="false">' + sun_icon + '<span>深色</span></button>'
        '<button type="button" class="util-btn" id="print-review">' + print_icon + '<span>打印 / PDF</span></button>'
        '</div>'
        '</div>'
        '<div class="blind-export-box" id="blind-export-box" hidden>'
        '<label for="blind-export-text">可复制此盲测重做摘要回贴给 $study-planner 记录到 practice/：</label>'
        '<textarea id="blind-export-text" class="tutor-fallback" rows="5" readonly></textarea>'
        '</div>'
        '<div class="search-row">'
        '<label class="sr-only" for="review-search">查找题目</label>'
        '<input id="review-search" class="review-search" type="search" placeholder="搜索题目标题、来源或复盘 (⌘K)" autocomplete="off">'
        '<p id="review-status" class="search-status" role="status" aria-live="polite"></p>'
        '</div>'
    )
    sidebar = '<aside class="review-sidebar"><nav aria-label="题目目录"><ul class="review-toc">' + ''.join(toc) + '</ul></nav></aside>'
    empty_state = '<div class="review-empty" id="review-empty" hidden><p>当前筛选条件下没有匹配题目。</p><button type="button" class="util-btn" id="review-clear-filters">显示全部题目</button></div>'
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + escape(csp, quote=True) + '">'
        '<title>' + title + '</title><style>' + css + '</style></head>'
        '<body data-storage-key="' + storage_key + '"><a class="skip-link" href="#review-main">跳到题解内容</a><div class="review-shell">'
        '<header class="review-header"><h1>' + title + '</h1><p class="subtitle">' + notice + '</p>' + toolbar + '</header>'
        '<div class="review-layout">' + sidebar + '<main id="review-main" class="review-cards">' + empty_state + ''.join(cards) + '</main></div>'
        '<footer>公式使用浏览器原生 MathML；图片已嵌入。本文档可离线阅读与打印，打印时自动展开全部解析。</footer>'
        '</div><script>' + script + '</script></body></html>'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', help='New .html scratch file outside shared records; existing paths are refused')
    parser.add_argument('--root', help='Shared course root for version-checked output')
    parser.add_argument('--path', help='Course-relative output path')
    parser.add_argument('--expected', help='SHA from course_records.py read, or absent')
    args = parser.parse_args()
    try:
        protected = args.root is not None
        if protected:
            if args.output or args.path is None or args.expected is None:
                raise ValueError('Protected output requires --root --path --expected and no --output')
            rel_dest = Path(args.path)
            if rel_dest.suffix != '.html' or not rel_dest.parts or rel_dest.parts[0] != 'reviews':
                raise ValueError('Rendered review destination must be an HTML file under reviews/')
            destination = Path(args.root) / args.path
        else:
            if not args.output or args.path is not None or args.expected is not None:
                raise ValueError('Use --output for scratch output, or the full protected-output options')
            destination = Path(args.output)
        if args.input == '-':
            raw_text = sys.stdin.read()
            base_dir = Path.cwd()
        else:
            source = Path(args.input)
            if source.resolve() == destination.resolve() or (destination.exists() and source.samefile(destination)):
                raise ValueError('Output must not overwrite source records')
            raw_text = source.read_text(encoding='utf-8')
            base_dir = source.resolve().parent
        payload = json.loads(raw_text)
        output = render(payload, base_dir)
        item_count = len(payload['items'])
        module_path = Path(__file__).with_name('course_records.py')
        spec = importlib.util.spec_from_file_location('course_records', module_path)
        records = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(records)
        if protected:
            saved = records.write_record(args.root, args.path, 'main', args.expected, output)
            print(json.dumps(dict(saved, items=item_count), ensure_ascii=False))
            return
        records.write_preview(destination, output.encode('utf-8'), '.html')
        print(json.dumps({'items': item_count, 'output': str(destination)}, ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, str(exc) + '\n')


if __name__ == '__main__':
    main()
