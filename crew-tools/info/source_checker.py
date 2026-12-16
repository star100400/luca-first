#!/usr/bin/env python3
"""source_checker.py — 출처 검증 도구 (루루 크루 정보탐색부)

마크다운/텍스트 파일에서 URL을 추출해 HTTP 상태를 점검하고,
따옴표로 인용된 문장이 실제 페이지 본문에 존재하는지 대조해
"출처에 없는 주장"을 표시하는 검증 리포트(.md)를 생성한다.
깨진 마크다운 링크(스킴 없음·오타 스킴·닫는 괄호 없음·빈 링크·없는 참조)도
탐지해 실패 처리한다.

종료 코드: 0 = 통과(모든 URL 정상 + 모든 인용 확인됨 + 깨진 링크 없음),
          1 = 실패, 2 = 사용법/파일 오류
"""
import argparse
import html
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

try:
    import requests
except ImportError:
    print("오류: requests 패키지가 필요합니다. pip install --user requests", file=sys.stderr)
    sys.exit(2)

KST = timezone(timedelta(hours=9))
# 괄호 포함 URL(위키백과 등)을 위해 ')'도 일단 포함해 잡고 균형으로 다듬는다.
URL_RE = re.compile(r'https?://[^\s\]\}>\"\'<]+')
# 인용 문장: 큰따옴표(ASCII/스마트), 낫표, 겹낫표, 겹꺾쇠, 스마트 홑따옴표.
# 여러 줄에 걸친 인용도 잡는다(빈 줄 포함 시 제외).
QUOTE_RES = [
    re.compile(r'"([^"]{4,500}?)"'),
    re.compile(r'“([^”]{4,500}?)”'),
    re.compile(r'「([^」]{4,500}?)」'),
    re.compile(r'『([^』]{4,500}?)』'),
    re.compile(r'«([^»]{4,500}?)»'),
    re.compile(r'‘([^’]{4,500}?)’'),
    # ASCII 홑따옴표: 영어 축약형(don't 등)의 아포스트로피를 피하려고
    # 앞뒤가 영숫자가 아닌 경우만 인용으로 본다. 한 줄 안에서만 잡는다.
    re.compile(r"(?<![A-Za-z0-9])'([^'\n]{4,200}?)'(?![A-Za-z0-9])"),
]
UA = "Mozilla/5.0 (compatible; LuluCrew-SourceChecker/1.0)"
DOC_EXTS = {'md', 'markdown', 'html', 'htm', 'txt', 'pdf', 'png', 'jpg', 'jpeg',
            'gif', 'svg', 'webp', 'csv', 'json', 'xml', 'log'}


def normalize(text: str) -> str:
    """비교용 정규화: 소문자화, 공백/구두점 변형 흡수."""
    t = html.unescape(text)
    t = t.lower()
    t = t.replace('“', '"').replace('”', '"').replace('‘', "'").replace('’', "'")
    t = t.replace('–', '-').replace('—', '-')
    # 구두점 차이는 인용 위조로 보지 않는다: 구두점을 공백으로 바꿔 흡수
    t = re.sub(r'[^\w\s]', ' ', t)
    t = re.sub(r'[\s\u00a0\u200b\ufeff]+', ' ', t)
    return t.strip()


def strip_html(raw: str) -> str:
    """HTML에서 본문 텍스트만 추출 (표준 라이브러리만 사용)."""
    raw = re.sub(r'(?is)<script.*?</script>', ' ', raw)
    raw = re.sub(r'(?is)<style.*?</style>', ' ', raw)
    raw = re.sub(r'(?is)<noscript.*?</noscript>', ' ', raw)
    raw = re.sub(r'(?s)<[^>]+>', ' ', raw)
    return html.unescape(raw)


def _blank(m) -> str:
    """매치 구간을 줄바꿈만 남기고 공백으로 지운다(줄 번호·오프셋 보존)."""
    return ''.join('\n' if ch == '\n' else ' ' for ch in m.group(0))


def mask_code(text: str) -> str:
    """펜스 코드 블록과 인라인 코드를 지운 텍스트를 반환한다.

    코드 안의 URL·따옴표 문자열은 출처 인용이 아니므로 검사 대상에서 뺀다.
    """
    text = re.sub(r'(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[ \t]*$|\Z)', _blank, text)
    text = re.sub(r'``[^`]+?``', _blank, text)
    text = re.sub(r'`[^`\n]+`', _blank, text)
    return text


def mask_for_quotes(text: str) -> str:
    """인용 추출용 마스킹: 코드 + 링크 목적지/제목 + HTML 태그를 지운다.

    링크 제목([텍스트](url "제목"))이나 HTML 속성값은 인용 문장이 아니다.
    """
    text = mask_code(text)
    # 참조 정의 줄 전체 (목적지·제목 포함)
    text = re.sub(r'(?m)^[ \t]{0,3}\[[^\]]+\]:.*$', _blank, text)
    # 인라인 링크 목적지·제목 ]( ... )
    text = re.sub(
        r'\]\(\s*(?:<[^>]*>|[^\s)]+)?(?:\s+(?:"[^"]*"|\'[^\']*\'|\([^)]*\)))?\s*\)',
        _blank, text)
    # HTML 태그 (속성값의 따옴표 제외)
    text = re.sub(r'<[^>\n]+>', _blank, text)
    return text


def _trim_url(url: str) -> str:
    url = url.rstrip('.,;:!?*」』”’')
    # 균형이 맞지 않는 닫는 괄호 제거: (https://.../path) 형태 대응
    while url.endswith(')') and url.count(')') > url.count('('):
        url = url[:-1].rstrip('.,;:!?*')
    return url


def extract_urls(text: str):
    """(url, 줄번호) 목록. 중복 URL은 첫 등장만 유지. 코드 안 URL은 제외."""
    masked = mask_code(text)
    seen = {}
    for i, line in enumerate(masked.splitlines(), 1):
        for m in URL_RE.finditer(line):
            url = _trim_url(m.group(0))
            if url and url not in seen:
                seen[url] = i
    return [(u, ln) for u, ln in seen.items()]


def extract_quotes(text: str):
    """(인용문, 줄번호) 목록.

    코드·링크 제목·HTML 속성 안의 따옴표는 제외하고, 공백 없는 단일 토큰
    (용어·라벨)은 인용 문장으로 보지 않는다.
    """
    masked = mask_for_quotes(text)
    out = []
    for rx in QUOTE_RES:
        for m in rx.finditer(masked):
            raw = m.group(1)
            if '\n\n' in raw:
                continue
            q = re.sub(r'\s+', ' ', raw).strip()
            if len(q) < 4:
                continue
            if q.startswith('http://') or q.startswith('https://'):
                continue
            if ' ' not in q:
                continue
            line = masked.count('\n', 0, m.start()) + 1
            out.append((q, line))
    out.sort(key=lambda x: x[1])
    return out


def _classify_dest(dest: str):
    """마크다운 링크 목적지가 깨진 링크인지 판정. (깨짐여부, 사유)"""
    if dest == '':
        return True, '빈 링크 (목적지 없음)'
    if dest.startswith('#'):
        return False, ''
    if dest.startswith(('./', '../', '/')):
        return False, ''
    m = re.match(r'^([A-Za-z][A-Za-z0-9+.\-]*):(.*)$', dest, re.S)
    if m:
        scheme, rest = m.group(1).lower(), m.group(2)
        if scheme in ('http', 'https'):
            if not rest.startswith('//'):
                return True, 'URL 형식 오류 (// 없음)'
            host = urlparse(dest).hostname
            if not host:
                return True, 'URL 형식 오류 (호스트 없음)'
            return False, ''
        if rest.startswith('//'):
            return True, f'http/https가 아닌 스킴 ({scheme}://)'
        return False, ''  # mailto:, tel:, doi: 등 비HTTP 스킴은 내부 링크로 취급
    # 스킴 없음
    if dest.startswith('www.'):
        return True, '스킴 없음 (www.로 시작)'
    first = dest.split('/')[0]
    if re.match(r'^[\w\-]+(\.[\w\-]+)+$', first):
        last = first.rsplit('.', 1)[1].lower()
        if last not in DOC_EXTS and last.isalpha() and len(last) >= 2:
            return True, '스킴 없는 도메인 링크'
    return False, ''


def detect_broken_links(text: str):
    """깨진 마크다운 링크 탐지. [{'line','snippet','reason'}] 반환."""
    masked = mask_code(text)
    broken = []
    seen_keys = set()

    def add(line, snippet, reason, core):
        key = (line, core)
        if key in seen_keys:
            return
        seen_keys.add(key)
        broken.append({'line': line, 'snippet': snippet.strip(), 'reason': reason})

    def line_of(pos):
        return masked.count('\n', 0, pos) + 1

    # 1) 참조 정의 수집 + 목적지 검사
    defs = {}
    for m in re.finditer(r'(?m)^[ \t]{0,3}\[([^\]]+)\]:[ \t]*(\S+)?', masked):
        ref = m.group(1).strip()
        if ref.startswith('^'):
            continue  # 각주 정의는 링크가 아님
        dest = (m.group(2) or '').strip('<>')
        defs[ref.lower()] = dest
        bad, reason = _classify_dest(dest)
        if bad:
            add(line_of(m.start()), f'[{ref}]: {dest}', reason, dest)

    # 2) 인라인 링크 [텍스트](목적지)
    for m in re.finditer(r'\[([^\]]*)\]\(', masked):
        link_text = m.group(1)
        line = line_of(m.start())
        i = m.end()
        n = len(masked)
        # 공백(줄바꿈 1회까지) 건너뛰기
        j = i
        newlines = 0
        while j < n and masked[j] in ' \t\r\n':
            if masked[j] == '\n':
                newlines += 1
                if newlines > 1:
                    break
            j += 1
        if j >= n or newlines > 1:
            add(line, f'[{link_text}](', '닫는 괄호 없음', f'[{link_text}](')
            continue
        dest = ''
        if masked[j] == '<':
            k = masked.find('>', j)
            if k == -1:
                add(line, f'[{link_text}](<...', '닫는 괄호 없음', f'[{link_text}](<')
                continue
            dest = masked[j + 1:k]
            j = k + 1
        elif masked[j] == ')':
            dest = ''
        else:
            depth = 0
            k = j
            while k < n:
                ch = masked[k]
                if ch == '\n':
                    break
                if ch in ' \t':
                    break
                if ch == '(':
                    depth += 1
                elif ch == ')':
                    if depth == 0:
                        break
                    depth -= 1
                k += 1
            dest = masked[j:k]
            j = k
            if j < n and masked[j] == '\n':
                add(line, f'[{link_text}]({dest}', '닫는 괄호 없음', dest)
                continue
        # 제목·닫는 괄호 확인
        k = j
        while k < n and masked[k] in ' \t':
            k += 1
        if k < n and masked[k] in '"\'':
            end = masked.find(masked[k], k + 1)
            if end == -1:
                add(line, f'[{link_text}]({dest} ...', '링크 제목 따옴표 닫힘 없음', dest)
                continue
            k = end + 1
            while k < n and masked[k] in ' \t':
                k += 1
        elif k < n and masked[k] == '(' and dest != '':
            end = masked.find(')', k + 1)
            if end == -1:
                add(line, f'[{link_text}]({dest} ...', '링크 제목 괄호 닫힘 없음', dest)
                continue
            k = end + 1
            while k < n and masked[k] in ' \t':
                k += 1
        if k >= n or masked[k] != ')':
            add(line, f'[{link_text}]({dest}', '닫는 괄호 없음', dest)
            continue
        bad, reason = _classify_dest(dest)
        if bad:
            add(line, f'[{link_text}]({dest})', reason, dest)

    # 3) 참조 링크 [텍스트][참조] — 정의가 없으면 깨진 링크
    for m in re.finditer(r'\[([^\]]+)\]\[([^\]]*)\]', masked):
        text_part, ref = m.group(1), m.group(2)
        if text_part.startswith('^') or ref.startswith('^'):
            continue
        key = (ref or text_part).strip().lower()
        if key not in defs:
            add(line_of(m.start()), f'[{text_part}][{ref}]',
                f'참조 정의 없음 ([{ref or text_part}]: 정의 필요)', f'ref:{key}')

    # 4) 본문 속 잘못된 URL 표기 (오타 스킴, 단일 슬래시, 맨 www.)
    for m in re.finditer(r'\b([A-Za-z][A-Za-z0-9+.\-]*)://([^\s\)\]\}>\"\'<]+)', masked):
        scheme = m.group(1).lower()
        if scheme not in ('http', 'https'):
            add(line_of(m.start()), m.group(0), f'오타/비표준 스킴 ({scheme}://)', m.group(0))
    for m in re.finditer(r'\bhttps?:/[^/\s]', masked):
        add(line_of(m.start()), masked[m.start():m.start() + 30].strip(),
            'URL 형식 오류 (슬래시 1개)', f'slash:{m.start()}')
    for m in re.finditer(r'(?:^|[\s(\[<"\'])www\.[^\s\)\]\}>\"\'<]+', masked):
        token = m.group(0).strip('([<"\'' + ' \t')
        add(line_of(m.start()), token, '스킴 없음 (www.로 시작)', token)

    broken.sort(key=lambda b: b['line'])
    return broken


def check_url(url: str, timeout: float):
    """URL 1건 점검. dict 반환."""
    result = {
        'url': url, 'final_url': url, 'status': None, 'redirects': [],
        'ok': False, 'error': None, 'body_text': '', 'content_type': '',
    }
    try:
        r = requests.get(url, timeout=timeout, allow_redirects=True,
                         headers={'User-Agent': UA})
        result['status'] = r.status_code
        result['final_url'] = r.url
        result['content_type'] = r.headers.get('Content-Type', '')
        result['redirects'] = [(h.status_code, h.url) for h in r.history]
        result['ok'] = r.status_code < 400
        if 'html' in result['content_type'] or r.text.lstrip().startswith('<'):
            result['body_text'] = strip_html(r.text)
        else:
            result['body_text'] = r.text
    except requests.exceptions.Timeout:
        result['error'] = f'타임아웃 ({timeout}초)'
    except requests.exceptions.TooManyRedirects:
        result['error'] = '리다이렉트 루프/과다'
    except requests.exceptions.ConnectionError as e:
        result['error'] = f'연결 오류: {e}'
    except (requests.exceptions.RequestException, ValueError) as e:
        result['error'] = f'요청 오류: {e}'
    return result


def quote_found(quote: str, pages: list):
    """인용문이 정상 응답 페이지 본문에 있는지 확인. (찾음여부, 매칭URL)

    404 등 실패 페이지 본문에만 있는 문장은 확인된 것으로 보지 않는다.
    """
    nq = normalize(quote)
    for p in pages:
        if not p['ok'] or not p['body_text']:
            continue
        if nq in normalize(p['body_text']):
            return True, p['final_url']
    return False, None


def main():
    ap = argparse.ArgumentParser(description='출처 URL·인용 검증 도구')
    ap.add_argument('input', help='검사할 마크다운/텍스트 파일')
    ap.add_argument('--report', help='리포트 출력 경로 (기본: <입력>.source-report.md)')
    ap.add_argument('--timeout', type=float, default=10.0, help='URL당 타임아웃 초 (기본 10)')
    ap.add_argument('--no-quote-check', action='store_true', help='인용 문장 대조를 건너뜀')
    args = ap.parse_args()

    if args.timeout <= 0:
        print('오류: --timeout은 0보다 커야 합니다.', file=sys.stderr)
        return 2
    src = Path(args.input)
    if not src.is_file():
        print(f'오류: 입력 파일이 없습니다: {src}', file=sys.stderr)
        return 2
    try:
        text = src.read_text(encoding='utf-8', errors='replace')
    except OSError as e:
        print(f'오류: 입력 파일을 읽을 수 없습니다: {e}', file=sys.stderr)
        return 2

    urls = extract_urls(text)
    quotes = [] if args.no_quote_check else extract_quotes(text)
    broken = detect_broken_links(text)
    now = datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S KST')

    print(f'검사 파일: {src} (URL {len(urls)}건, 인용 {len(quotes)}건, 깨진 링크 {len(broken)}건)')
    pages = []
    for url, ln in urls:
        r = check_url(url, args.timeout)
        r['line'] = ln
        pages.append(r)
        st = r['status'] if r['status'] is not None else 'ERR'
        redir = f" → {r['final_url']}" if r['final_url'] != url else ''
        print(f'  [{st}] {url}{redir}' + (f" ({r['error']})" if r['error'] else ''))
    for b in broken:
        print(f"  [깨진 링크] 줄 {b['line']}: {b['snippet']} — {b['reason']}")

    quote_results = []
    for q, ln in quotes:
        found, matched = quote_found(q, pages)
        quote_results.append({'quote': q, 'line': ln, 'found': found, 'matched_url': matched})
        print(f'  인용 {"✓ 확인" if found else "✗ 출처에 없음"} (줄 {ln}): "{q[:60]}"')

    url_fail = [p for p in pages if not p['ok']]
    quote_fail = [q for q in quote_results if not q['found']]
    no_target = not urls and not quotes
    passed = not url_fail and not quote_fail and not broken and not no_target
    # URL이 하나도 없는데 인용만 있으면 검증 불가 → 실패 처리
    if quotes and not urls:
        passed = False

    report_path = Path(args.report) if args.report else src.with_name(src.stem + '.source-report.md')
    lines = []
    lines.append(f'# 출처 검증 리포트: {src.name}')
    lines.append('')
    lines.append(f'- 검사 일시: {now}')
    lines.append(f'- 원본 파일: `{src}`')
    lines.append(f'- URL: {len(pages)}건 (정상 {len(pages)-len(url_fail)}, 실패 {len(url_fail)})')
    lines.append(f'- 인용 문장: {len(quote_results)}건 (확인 {len(quote_results)-len(quote_fail)}, 출처에 없음 {len(quote_fail)})')
    lines.append(f'- 깨진 링크: {len(broken)}건')
    if no_target:
        lines.append('- 검증 대상 없음: URL도 인용도 없어 검증할 수 없음')
    lines.append(f'- **판정: {"✅ 통과" if passed else "❌ 실패"}** (종료 코드 {0 if passed else 1})')
    lines.append('')
    lines.append('## URL 점검')
    lines.append('')
    lines.append('| 상태 | URL | 최종 URL | 리다이렉트 | 비고 |')
    lines.append('|---|---|---|---|---|')
    for p in pages:
        st = str(p['status']) if p['status'] is not None else 'ERR'
        mark = '✅' if p['ok'] else '❌'
        redir = ' → '.join(f'{c}' for c, _ in p['redirects']) if p['redirects'] else '-'
        note = p['error'] or (f"줄 {p['line']}")
        lines.append(f"| {mark} {st} | {p['url']} | {p['final_url']} | {redir} | {note} |")
    if not pages:
        lines.append('| - | (URL 없음) | - | - | - |')
    lines.append('')
    lines.append('## 깨진 링크')
    lines.append('')
    if broken:
        lines.append('| 줄 | 링크 | 사유 |')
        lines.append('|---|---|---|')
        for b in broken:
            snippet = b['snippet'].replace('|', '\\|')
            lines.append(f"| {b['line']} | {snippet} | {b['reason']} |")
    else:
        lines.append('깨진 링크 없음.')
    lines.append('')
    lines.append('## 인용 문장 대조')
    lines.append('')
    if quote_results:
        lines.append('| 결과 | 인용 문장 | 줄 | 확인된 출처 |')
        lines.append('|---|---|---|---|')
        for q in quote_results:
            if q['found']:
                lines.append(f"| ✅ 확인됨 | \"{q['quote']}\" | {q['line']} | {q['matched_url']} |")
            else:
                lines.append(f"| ❌ **출처에 없는 주장** | \"{q['quote']}\" | {q['line']} | (어느 페이지 본문에서도 발견 안 됨) |")
    else:
        lines.append('인용 문장 없음 (또는 --no-quote-check).')
    lines.append('')
    lines.append('## 판정 기준')
    lines.append('')
    lines.append('- URL: 최종 HTTP 상태 400 이상이거나 연결/타임아웃 오류면 실패. 리다이렉트(3xx 경유) 자체는 실패가 아니며 최종 URL을 기록한다.')
    lines.append('- 깨진 링크: 스킴 없음(www.), 오타 스킴(htps:// 등), 닫는 괄호 없음, 빈 링크, 참조 정의 없는 참조 링크는 실패.')
    lines.append('- 인용: 따옴표(" ", “ ”, 「 」, 『 』, « », ‘ ’, \' \') 문장이 정상 응답 페이지 본문 중 하나에 정규화(대소문자·공백·구두점 무시) 기준으로 존재해야 한다. 없으면 "출처에 없는 주장"으로 실패. 코드·링크 제목·HTML 속성 안의 따옴표와 공백 없는 단일 토큰(용어·라벨)은 인용으로 보지 않는다.')
    lines.append('- URL도 인용도 없으면 검증 대상이 없어 실패 처리한다.')
    lines.append('- 주의: 본문 대조는 서버가 반환한 HTML 텍스트 기준이다. 자바스크립트로 렌더링되는 내용은 잡히지 않을 수 있다.')
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except OSError as e:
        print(f'오류: 리포트를 쓸 수 없습니다: {e}', file=sys.stderr)
        return 2

    print(f'리포트: {report_path}')
    print(f'판정: {"통과" if passed else "실패"} (URL 실패 {len(url_fail)}건, 인용 실패 {len(quote_fail)}건, 깨진 링크 {len(broken)}건)')
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
