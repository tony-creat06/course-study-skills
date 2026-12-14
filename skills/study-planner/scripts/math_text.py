"""Shared student-facing text, MathML and final-page presentation checks.

This is a prose heuristic, not a TeX parser. An unescaped dollar followed by an
amount can be currency; explicit dollar delimiters and symbolic continuations
remain mathematical. Ambiguous single-letter continuations are treated as math.
"""
import json
from html import unescape
from html.parser import HTMLParser
import re
import xml.etree.ElementTree as ET

_AMOUNT = re.compile(r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?')
_SYMBOL = re.compile(r'[+^=*/_\\{}<>≤≥≠≈×÷∑∫]')
_MATH_WORD = re.compile(r'(?:sin|cos|tan|cot|sec|csc|log|ln|exp|sqrt)(?=\b)', re.I)
_PROSE_JOIN = re.compile(r'(?:and|or|to|then|but|plus|each|per|for|from|at)\b', re.I)


def _escaped(text, position):
    start = position
    while start and text[start - 1] == '\\':
        start -= 1
    return (position - start) % 2 == 1


def _next_dollar(text, start):
    for position in range(start, len(text)):
        if text[position] == '\n':
            break
        if text[position] == '$' and not _escaped(text, position):
            return position
    return None


def _numeric_math_tail(value):
    # Only simple numeric/algebraic continuation is recognized; ordinary words
    # such as "then use" must not turn a price followed by math into one formula.
    value = re.sub(r'\b(?:and|or)\b', ' ', value, flags=re.I)
    has_variable = bool(re.search(r'\b[A-Za-z]\b', value))
    value = re.sub(r'\b[A-Za-z]\b', '', value)
    return bool((value.strip() or has_variable)
                and re.fullmatch(r'[\d\s.,;:!?()+^=*/_\\{}\[\]<>–—-]*', value))


def is_currency_dollar(text, position):
    """Whether this exact unescaped dollar begins a prose currency amount.

    Bare amounts, sentence punctuation, and ordinary prose after an amount are
    allowed, including successive prices. A closing dollar, mathematical
    operator, or single-letter variable keeps the expression mathematical.
    """
    if (position < 0 or position >= len(text) or text[position] != '$'
            or _escaped(text, position)
            or (position and text[position - 1] == '$')
            or text[position + 1:position + 2] == '$'):
        return False
    match = _AMOUNT.match(text, position + 1)
    if not match:
        return False
    end = match.end()
    following = text[end:end + 1]
    # Allow closing Markdown emphasis (*$5*, **$5**) without accepting multiplication ($5*x).
    if following == '*' and position > 0 and text[position - 1] == '*':
        after_emph = text[end:].lstrip('*')
        next_ch = after_emph[:1]
        if not next_ch or next_ch.isspace() or next_ch in '.,;:!?，。；：！？、（）【】()[]—–-' or '\u3400' <= next_ch <= '\u9fff':
            end = len(text) - len(after_emph)
            following = next_ch
    # Do not accept a numeric prefix of a variable, long decimal, or expression.
    if following and (following.isalnum() and not '\u3400' <= following <= '\u9fff'):
        return False
    if following == '.' and text[end + 1:end + 2].isdigit():
        return False
    if following == '$' or (following and _SYMBOL.match(following)):
        return False
    if following and not (following.isspace() or following in '.,;:!?，。；：！？、（）【】()[]—–-'
                          or '\u3400' <= following <= '\u9fff'):
        return False
    line_end = text.find('\n', end)
    if line_end < 0:
        line_end = len(text)
    tail = text[end:line_end].lstrip()
    if not tail:
        return True
    if tail[0] in '）】':
        return True
    if tail[0] in '-–—':
        # A price range can be prose; a numerical subtraction is mathematical.
        return bool(re.match(r'[-–—]\s*\$\d', tail))
    if _SYMBOL.match(tail) or _MATH_WORD.match(tail):
        return False
    # In price prose, "a day" is an article followed by a noun, not a lone
    # variable. Explicit closing dollars below still keep "$2 a day$" as math.
    article_prose = re.match(r'a\s+[A-Za-z]{2,}(?=$|[\s$.,;:!?])', tail, re.I)
    if re.match(r'[A-Za-z](?=$|[\s$+^=*/_\\{}<>.,;:!?])', tail) and not article_prose:
        return False
    next_dollar = _next_dollar(text, end)
    if next_dollar is None and tail[0] in '([0123456789' and _numeric_math_tail(tail):
        return False
    if next_dollar is not None:
        between = text[end:next_dollar].strip()
        if not between:
            return False
        # A second amount is another price, not the closer of the first one.
        if _AMOUNT.match(text, next_dollar + 1):
            return True
        if _numeric_math_tail(between):
            return False
        # A final dollar is an explicit closer, even after prose-like words.
        # When another math span follows a price ("$5 and $x$"), prose can make
        # the boundary clear without swallowing the following mathematical span.
        if _next_dollar(text, next_dollar + 1) is None:
            return False
        if not (re.search(r'[.,;:!?，。；：！？、\u3400-\u9fff]', between)
                or _PROSE_JOIN.match(between)):
            return False
    return True


def has_math_dollars(text):
    """Return whether text contains an unescaped, non-currency dollar.

    Intended for renderers that require native rendered math and reject raw TeX.
    Does not skip code: the caller decides which text nodes belong to its policy.
    """
    return any(char == '$' and not _escaped(text, position)
               and not is_currency_dollar(text, position)
               for position, char in enumerate(text))


RAW_TEX = re.compile(
    r'\\(?:frac|dfrac|tfrac|cfrac|sqrt|begin|end|partial|hbar|hslash|hphantom|nabla|ell|'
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
    r'|\\[()\[\]]|\\(?:boxed|lvert|rvert|lVert|rVert|cdotp|quad|qquad|displaystyle|limits|dots|'
    r'mathring|overset|underset|varnothing|mathop|mathbin|mathrel|bigl|bigr|bold|imath|jmath|Re|Im|pmatrix|'
    r'textstyle|scriptscriptstyle|scriptstyle|hspace|mathbbm|'
    r'Longrightarrow|Longleftarrow|Longleftrightarrow|longleftrightarrow|longmapsto|'
    r'searrow|swarrow|nearrow|nwarrow|varpropto|nleq|ngeq|oiint|oiiint|iiiint|'
    r'longrightarrow|longleftarrow|subsetneq|uparrow|downarrow|Uparrow|Downarrow|updownarrow|Updownarrow|'
    r'lnot|neg|land|lor|nexists|therefore|because|surd|odot|prime|dag|varkappa|'
    r'geqslant|leqslant|wedge|vee|mid|Vert|vert|lbrace|rbrace|lceil|rceil|lfloor|rfloor|'
    r'\w{2,}(?=\s*\{))(?![A-Za-z])|(?<![\w\\])(?:frac|dfrac|sqrt|mathrm|mathbf)\s*\{')
_WINDOWS_PATH = re.compile(r'\b[A-Za-z]:\\(?:[^\\\s<>{}]+\\[^\s<>]*|[^\\\s<>{}]+\.[A-Za-z0-9]+)')
_SHELL_ENV_VAR = re.compile(r'(?<!\\)\$[A-Z][A-Z0-9_]{1,}\b')
_SUITE_SKILL = re.compile(r'\$(?:study-planner|course-study|exam-analysis|practice-builder|study-notes)(?![A-Za-z0-9_-])')
_STRICT_SUBSUP = re.compile(r'[_^]\s*\{|(?<![a-zA-Z0-9_])[A-Za-zΑ-ω]_(?:\d+|[a-zA-ZΑ-ω]|net|kin|pot|max|min|avg|rms|total|ext|int|eff|cm|eq|initial|final|in|out|ref|crit|rot|rad|rel|tot|period|Av|mean|peak|loss|fric|drag|spring|rest|grav|air|[A-Za-z]{2,12}(?=\s*[=<>≈±×÷∝]))(?![a-zA-Z0-9_])|[A-Za-zΑ-ω0-9)]\^(?:[-+−]?\d|[a-zA-Z(])')

# Ignore filename/URL underscores only for the ambiguous subscript heuristic.
_FILE_TOKEN = re.compile(r'(?:https?://[^\s<>]+|(?:[\w.-]+/)*[\w.-]+\.(?:html?|pdf|md|json|csv|txt|py|png|jpe?g|svg|ipynb)\b)', re.I)
# Catch spaced source notation in prose, without treating Python XOR or a file path as a formula.
_SPACED_MATH = re.compile(
    r'(?<=[A-Za-zΑ-ω0-9)])\s*\^\s*(?:[-+−]?\s*\d|[A-Za-zΑ-ω(])'
    r'|(?<![A-Za-z0-9_])[A-Za-zΑ-ω]\s*_\s*(?:\d+|[A-Za-zΑ-ω])(?![A-Za-z0-9_])'
    r'|(?<=[A-Za-zΑ-ω0-9²³)])\s*\\[,;:!](?=\s*[A-Za-zΑ-ω0-9(\\])')
_MATH_TAG = re.compile(r'(?<![a-zA-Z0-9_])m_(?:inline|block|display)\s*\(|</?(?:math|mfrac|mrow|msup|msub|msubsup|mroot|msqrt|mtable|mi|mn|mo|mtext)(?=[\s/>])', re.I)
_LETTER_INDEX = re.compile(r'(?<![A-Za-zΑ-ω0-9_])([A-Za-zΑ-ω])_([a-zA-ZΑ-ω])(?![A-Za-zΑ-ω0-9_^])')


def index_matches(value):
    """Recognize isolated single-letter subscripts in legacy HTML prose only."""
    start = 0
    for file in _FILE_TOKEN.finditer(value):
        yield from _LETTER_INDEX.finditer(value, start, file.start())
        start = file.end()
    yield from _LETTER_INDEX.finditer(value, start)


_PROGRAM = re.compile(r'^\s*(?:import |from |def |return |print\(|[A-Za-z_]\w*\s*(?:=|\+=|-=))')


def find_raw_math_token(value, *, strict=False, in_code=False):
    """Return the first raw LaTeX/math token found in value, or None if clean."""
    inspected = _WINDOWS_PATH.sub('', value or '')
    if in_code:
        inspected = _SHELL_ENV_VAR.sub('', inspected)
    inspected = _SUITE_SKILL.sub(lambda m: m.group(0) if _escaped(inspected, m.start()) else '', inspected)
    m = RAW_TEX.search(inspected)
    if m:
        return m.group(0)
    if strict:
        # A standalone unrecognized command surrounded by mathematical context is suspect.
        if not in_code:
            unknown = re.search(r'(?<![\w./:\\])\\[A-Za-z]{2,}(?![A-Za-z./\\])', inspected)
            if unknown and re.search(r'[=≈≠≤≥∫∑→⇒↘±∝]|[α-ωΑ-Ω]|(?:^|\s)[A-Za-z](?=\s|$)|箭头|推导|公式|符号|积分|向量|方向', inspected):
                return unknown[0]
        candidates = _FILE_TOKEN.sub('', inspected)
        if in_code and _PROGRAM.match(candidates):
            candidates = re.sub(r'\b[A-Za-z]\w*_\w+\b', '', candidates)
        m2 = _MATH_TAG.search(inspected) or _STRICT_SUBSUP.search(candidates)
        if not m2 and not in_code:
            m2 = _SPACED_MATH.search(candidates)
        if m2:
            return m2.group(0)
    if has_math_dollars(inspected):
        idx = next(
            (i for i, ch in enumerate(inspected)
             if ch == '$' and not _escaped(inspected, i) and not is_currency_dollar(inspected, i)),
            inspected.find('$'),
        )
        return inspected[max(0, idx - 6):idx + 18].strip() or '$'
    return None


def has_raw_math(value, *, strict=True, in_code=False):
    return find_raw_math_token(value, strict=strict, in_code=in_code) is not None


def student_issues(source):
    """Check readable Markdown, including formulas disguised as code. Preserve line numbers."""
    source = re.sub(r'<!--.*?-->', lambda m: '\n' * m[0].count('\n'), source, flags=re.S)
    issues = []
    fence, program = '', False
    for index, raw in enumerate(source.splitlines(), 1):
        line = unescape(raw)
        marker = re.match(r'^\s*(`{3,}|~{3,})\s*([\w+-]*)', line)
        if marker:
            if not fence:
                if marker[1][0] != '`' or '`' not in line[marker.end():]:
                    fence = marker[1]
                    program = marker[2].lower() in {'python', 'py', 'javascript', 'js', 'c', 'cpp', 'r', 'matlab', 'julia', 'bash', 'sh'}
            elif line.strip().strip(fence[0]) == '' and len(marker[1]) >= len(fence):
                fence, program = '', False
        inspected = _SHELL_ENV_VAR.sub('', line)
        if program:
            inspected = re.sub(r'\b[A-Za-z]\w*_\w+\b', '', inspected)
        token = find_raw_math_token(inspected, strict=True, in_code=program)
        if not token and not fence and ('<' in inspected or '*' in inspected):
            joined = re.sub(r'</?(?:span|strong|b|em|i|mark|small)\b[^>]*>|\*{1,3}', '', inspected, flags=re.I)
            token = find_raw_math_token(joined, strict=True)
        if token:
            issues.append({'line': index, 'column': max(0, line.find(token)) + 1,
                           'kind': 'raw-math', 'severity': 'error',
                           'message': 'Replace formula source with readable Unicode or typeset math.'})
    return issues


TOKENS = re.compile(r'\$\$|\$|\\[()[\]]')
BARE_COMMAND = re.compile(r'(?<![\\\w])(?:mathrm|mathbf|mathit|mathbb|mathcal|operatorname|frac|sqrt)\s*\{')
PLAIN_TEX = re.compile(r'\\(?:frac|sqrt|partial|hbar|psi|omega|lambda|alpha|beta|theta|sum|int|mathrm|mathbf|operatorname)(?![A-Za-z])')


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


def scan_markdown_math(source, *, legacy=False, chat=False):
    """Return (issues, validly delimited ranges). No evaluation of TeX."""
    if not legacy:
        source = re.sub(r"<!--.*?-->", lambda m: blank(m[0]), source, flags=re.S)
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
        if _escaped(text, token.start()):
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
                if not legacy:
                    if not body.strip():
                        report(start, 'empty-math', 'Math delimiters contain no formula.')
                    if opener in ('$', r'\(') and ('\n' in body or '\r' in body
                                                  or (opener == '$' and body != body.strip())):
                        report(start, 'inline-math', 'Keep inline math on one line and snug inside dollar signs.')
                    if opener in ('$$', r'\[') and '\n' in body:
                        prefix = text[text.rfind('\n', 0, start) + 1:start]
                        if prefix.lstrip().startswith('>') or re.search(r'\n[ \t>]*>[ \t]*\Z', body):
                            report(start, 'quoted-display', 'Move multiline display math outside the Markdown quote.')
                    if re.search(r'\n[ \t]*\n', body) or body != source[content_start:token.start()]:
                        report(start, 'math-boundary', 'A formula crosses a paragraph or code boundary.')
                    if _MATH_TAG.search(body) or '`' in body:
                        report(start, 'math-markup', 'Internal markup inside math.')
                    environments = []
                    for env in re.finditer(r'\\(begin|end)\s*\{([A-Za-z*]+)\}', body):
                        if env[1] == 'begin':
                            environments.append(env[2])
                        elif not environments or environments.pop() != env[2]:
                            report(content_start + env.start(), 'environment', 'Mismatched math environment.')
                    if environments:
                        report(start, 'environment', 'Unclosed math environment.')
                for bare in BARE_COMMAND.finditer(body):
                    report(content_start + bare.start(), 'missing-backslash',
                           'Possible missing backslash before a TeX command; check the original formula.')
                braces = []
                for brace in re.finditer(r'[{}]', body):
                    if _escaped(body, brace.start()):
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
            # Suite skill invocations ($study-planner, $course-study, ...) are command text.
            if value == '$' and _SUITE_SKILL.match(text, token.start()):
                continue
            # Classify each price locally, including multiple prices on one line.
            if value == '$' and is_currency_dollar(text, token.start()):
                continue
            if not legacy and value == '$':
                variable = _SHELL_ENV_VAR.match(text, token.start())
                if variable:
                    closer = _next_dollar(text, variable.end())
                    suffix = text[variable.end():closer].lstrip()
                    if closer is None or (closer > variable.end() and not _SYMBOL.match(suffix)
                                          and not suffix.startswith(('-', '(', '['))):
                        continue
            if not (legacy or chat) and value.startswith('\\'):
                report(token.start(), 'delimiter', 'Use dollar delimiters in saved Markdown.')
            active = (token.start(), value, token.end())
        else:
            report(token.start(), 'delimiter', 'Math closing delimiter has no opening delimiter.')
    if active:
        report(active[0], 'delimiter', 'Unclosed math delimiter.')
        spans.append((active[0], len(text)))
    # Preserve code in the presentation pass: wrapping a formula in code
    # does not make it render. Legacy diagnostics deliberately ignore code.
    outside = list(text if legacy else source)
    for start, end in spans:
        outside[start:end] = blank(text[start:end])
    if not legacy:
        issues.extend(student_issues(''.join(outside)))
        return sorted(issues, key=lambda x: (x['line'], x['column'])), spans
    outside_text = _WINDOWS_PATH.sub(lambda m: blank(m.group(0)), ''.join(outside))
    for command in PLAIN_TEX.finditer(outside_text):
        if _escaped(outside_text, command.start()):
            continue
        report(command.start(), 'outside-math', 'TeX command outside a math delimiter; inspect presentation.', 'warning')
    return sorted(issues, key=lambda x: (x['line'], x['column'])), spans


def markdown_math_issues(source, *, chat=False):
    return scan_markdown_math(source, chat=chat)[0]


_ARITY = {'mfrac': 2, 'msup': 2, 'msub': 2, 'msubsup': 3, 'mroot': 2,
          'mover': 2, 'munder': 2, 'munderover': 3}
_LEAF = {'mi', 'mo', 'mn', 'mtext'}
_EMPTY = {'mprescripts', 'none', 'mspace'}
_CONTAINERS = {'math', 'mrow', 'msqrt', 'mtable', 'mtr', 'mtd', 'mmultiscripts', 'mpadded', 'mphantom'}


def _tag(el):
    return el.tag.rsplit('}', 1)[-1]


def validate_math(root, where=''):
    """Check the structural subset used by the offline renderers."""
    def fail(tag):
        raise ValueError('Invalid MathML ' + tag + where + ': check operands, grouping and notation')

    def visit(el, parent):
        tag = _tag(el)
        children = [_tag(c) for c in el]
        body = (el.text or '').strip()
        if tag == 'math' and (parent or el.get('display', 'inline') not in {'inline', 'block'}):
            fail(tag)
        if tag in _LEAF:
            shorthand = re.search(r'[\^_]\s*[\w{(]|(?:\w|\))\s*=\s*[\w(]|\d\s*/\s*[\d(]', body)
            if len(el) or (not body and tag != 'mtext') or shorthand:
                fail(tag)
            return
        if body or any((c.tail or '').strip() for c in el):
            fail(tag)
        if tag in _EMPTY:
            if len(el) or (tag != 'mspace' and parent != 'mmultiscripts'):
                fail(tag)
            return
        if tag not in _CONTAINERS and tag not in _ARITY:
            fail(tag)
        if tag in _ARITY and len(el) != _ARITY[tag]:
            fail(tag)
        if tag in _ARITY and any(not ''.join(c.itertext()).strip() for c in el):
            fail(tag)
        if tag in {'math', 'msqrt', 'mtable', 'mtr'} and not ''.join(el.itertext()).strip():
            fail(tag)
        if (tag == 'mtable' and set(children) != {'mtr'}) or (tag == 'mtr' and set(children) != {'mtd'}):
            fail(tag)
        if (tag == 'mtr' and parent != 'mtable') or (tag == 'mtd' and parent != 'mtr'):
            fail(tag)
        if tag == 'mmultiscripts':
            if len(el) < 3 or children[0] in _EMPTY or children.count('mprescripts') > 1:
                fail(tag)
            split = children.index('mprescripts') if 'mprescripts' in children else len(el)
            if (split - 1) % 2 or (split < len(el) and (len(el)-split-1) % 2):
                fail(tag)
        for child in el:
            visit(child, tag)

    visit(root, '')
    if not ''.join(root.itertext()).strip():
        fail('math')


class StudentPage(HTMLParser):
    """Scan final student text (including collapsed solutions) without examining scripts or metadata."""
    def __init__(self):
        super().__init__()
        self.skip = None
        self.code = 0
        self.stack = []
        self.sources = []
        self.included_sources = set()
        self.unresolved_sources = set()
        self.prose = []

    def boundary(self, tag):
        # Inline emphasis can split one visible command across several text nodes.
        if tag not in {'span', 'b', 'i', 'em', 'strong', 'small', 'a', 'mark', 'u', 's', 'abbr'}:
            if len(self.prose) > 1:
                self.inspect(''.join(self.prose))
            self.prose.clear()

    def inspect(self, value):
        if find_raw_math_token(value, strict=True, in_code=bool(self.code)):
            raise ValueError('Raw LaTeX in HTML at line ' + str(self.getpos()[0]))

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        self.boundary(tag)
        if tag in {'script', 'style'}:
            self.skip = tag
            return
        attributes = dict(attrs)
        if tag == 'meta' and attributes.get('name') == 'feedback-versions':
            values = json.loads(attributes.get('content') or '[]')
            if not isinstance(values, list):
                raise ValueError('Invalid feedback-versions')
            self.sources.extend(v for v in values if isinstance(v, dict))
        if tag == 'meta' and attributes.get('name') == 'note-coverage':
            coverage = json.loads(attributes.get('content') or '[]')
            if not isinstance(coverage, list):
                raise ValueError('Invalid note-coverage')
            for entry in coverage:
                if not isinstance(entry, dict) or not isinstance(entry.get('source_refs'), list):
                    raise ValueError('Invalid note coverage entry')
                included = entry.get('status') in ('included', 'merged') and entry.get('item_ids')
                target = self.included_sources if included else self.unresolved_sources
                target.update(ref for ref in entry['source_refs'] if isinstance(ref, str))
        for key in ('alt', 'title', 'aria-label', 'placeholder'):
            self.inspect(attributes.get(key) or '')
        if tag in {'code', 'pre'}:
            self.code += 1
        if tag == 'math' or self.stack:
            node = ET.Element(tag, attributes)
            if self.stack:
                self.stack[-1].append(node)
            self.stack.append(node)

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip == tag:
                self.skip = None
            return
        self.boundary(tag)
        if tag in {'code', 'pre'}:
            self.code = max(0, self.code - 1)
        if self.stack:
            el = self.stack.pop()
            if el.tag != tag:
                raise ValueError('Invalid MathML closing tag')
            if not self.stack:
                validate_math(el)

    def handle_data(self, data):
        if self.skip:
            return
        self.inspect(data)
        if not self.stack and not self.code:
            self.prose.append(data)
        if self.stack:
            node = self.stack[-1]
            if len(node):
                node[-1].tail = (node[-1].tail or '') + data
            else:
                node.text = (node.text or '') + data

    def close(self):
        super().close()
        self.boundary('document')
        if self.stack:
            raise ValueError('Unclosed MathML')
