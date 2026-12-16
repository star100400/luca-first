#!/usr/bin/env python3
"""research_log.py — 탐색 로그 CLI (루루 크루 정보탐색부)

탐색 로그 파일 생성(new), 항목 추가(add: 쿼리·URL·스니펫·일시 자동 기록),
보고서 스켈레톤 생성(report)을 제공한다. 로그 파일 자체가 마크다운이라
사람이 바로 읽을 수 있고, report가 이를 파싱해 보고서 뼈대를 만든다.

검증 규칙:
- 빈 주제/쿼리/URL, 형식에 맞지 않는 URL(http/https + 호스트)은 거부한다.
- 같은 쿼리+URL 중복 항목은 거부한다(같은 URL·다른 쿼리는 허용).
- 로그 헤더가 없는 파일, 쿼리/URL이 누락된 항목, 중복된 항목 번호는
  깨진 로그로 보고 거부한다.
- 필드의 개행은 공백으로 바꿔 가짜 항목/필드 삽입을 막는다.
- report는 기존 보고서 파일을 --force 없이 덮어쓰지 않는다.

종료 코드: 0 = 성공, 2 = 사용법/파일 오류
"""
import argparse
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlparse

KST = timezone(timedelta(hours=9))


class LogError(Exception):
    """로그 파일 형식 오류."""


def now_str():
    return datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S KST')


def slugify(text: str) -> str:
    s = re.sub(r'[^\w가-힣]+', '-', text.strip()).strip('-')
    return s or 'research'


def sanitize_field(text: str) -> str:
    """필드 값의 개행·연속 공백을 한 칸 공백으로 바꾼다(개행 주입 방지)."""
    return re.sub(r'\s+', ' ', (text or '').replace('\r', ' ').replace('\n', ' ')).strip()


def validate_url(url: str):
    """http/https + 호스트 형식을 검사. 정상이면 다듬은 URL, 아니면 None."""
    u = (url or '').strip()
    if not u or re.search(r'\s', u):
        return None
    try:
        p = urlparse(u)
        _ = p.port  # 잘못된 포트는 여기서 ValueError
    except ValueError:
        return None
    if p.scheme not in ('http', 'https'):
        return None
    host = p.hostname
    if not host:
        return None
    if host != 'localhost' and '.' not in host:
        return None
    return u


def _url_key(url: str):
    """중복 비교용 URL 키 (스킴·호스트 소문자, 끝 슬래시 무시)."""
    p = urlparse(url)
    path = p.path.rstrip('/') or '/'
    return (p.scheme.lower(), p.netloc.lower(), path, p.query)


def parse_log(path: Path):
    """로그 파일에서 주제와 항목 목록을 파싱하고 형식을 검증한다.

    형식이 깨졌으면 LogError를 던진다: 헤더 없음, 항목 번호 중복,
    쿼리/URL 누락, URL 형식 오류.
    """
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as e:
        raise LogError(f'로그 파일을 읽을 수 없습니다: {e}')
    m = re.search(r'^# 탐색 로그: (.+)$', text, re.M)
    if not m:
        raise LogError('탐색 로그 형식이 아닙니다 (# 탐색 로그: 헤더 없음)')
    topic = m.group(1).strip()
    if not topic:
        raise LogError('탐색 로그 형식이 아닙니다 (주제가 비어 있음)')
    entries = []
    current = None
    for line in text.splitlines():
        hm = re.match(r'^### (\d+)\. (.+?)\s*$', line)
        if hm:
            current = {'num': int(hm.group(1)), 'ts': hm.group(2).strip(),
                       'query': '', 'url': '', 'snippet': '', 'note': ''}
            entries.append(current)
            continue
        if current is None:
            continue
        fm = re.match(r'^- (쿼리|URL|스니펫|메모): (.*)$', line)
        if fm:
            key = {'쿼리': 'query', 'URL': 'url', '스니펫': 'snippet', '메모': 'note'}[fm.group(1)]
            current[key] = fm.group(2).strip()
    seen = set()
    for e in entries:
        if e['num'] in seen:
            raise LogError(f"깨진 로그: 항목 번호 중복 ({e['num']}번)")
        seen.add(e['num'])
        if not e['query']:
            raise LogError(f"깨진 로그: 항목 {e['num']}번 쿼리 누락")
        if not e['url']:
            raise LogError(f"깨진 로그: 항목 {e['num']}번 URL 누락")
        if validate_url(e['url']) is None:
            raise LogError(f"깨진 로그: 항목 {e['num']}번 URL 형식 오류: {e['url']}")
    return topic, entries


def _load_log(path: Path):
    """(topic, entries) 또는 오류 시 (None, 종료코드) 반환용 헬퍼."""
    if not path.is_file():
        print(f'오류: 로그 파일이 없습니다: {path}', file=sys.stderr)
        return None
    try:
        return parse_log(path)
    except LogError as e:
        print(f'오류: {e}', file=sys.stderr)
        return None


def cmd_new(args):
    topic = sanitize_field(args.topic)
    if not topic:
        print('오류: 탐색 주제가 비어 있습니다.', file=sys.stderr)
        return 2
    author = sanitize_field(args.author) or '정보탐색부'
    ts = now_str()
    if args.output:
        path = Path(args.output)
    else:
        d = Path(args.dir) if args.dir else Path.cwd()
        stamp = datetime.now(KST).strftime('%Y%m%d-%H%M%S')
        path = d / f'{slugify(topic)}-{stamp}.log.md'
    if path.is_dir():
        print(f'오류: 출력 경로가 디렉터리입니다: {path}', file=sys.stderr)
        return 2
    if path.exists() and not args.force:
        print(f'오류: 파일이 이미 있습니다: {path} (--force로 덮어쓰기)', file=sys.stderr)
        return 2
    content = (
        f'# 탐색 로그: {topic}\n\n'
        f'- 생성: {ts}\n'
        f'- 담당: {author}\n'
        f'- 상태: 진행 중\n\n'
        f'## 항목\n'
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
    except OSError as e:
        print(f'오류: 로그 파일을 쓸 수 없습니다: {e}', file=sys.stderr)
        return 2
    print(f'로그 생성: {path}')
    return 0


def cmd_add(args):
    path = Path(args.logfile)
    loaded = _load_log(path)
    if loaded is None:
        if not path.is_file():
            print('(먼저 new로 생성하세요)', file=sys.stderr)
        return 2
    _, entries = loaded

    query = sanitize_field(args.query)
    if not query:
        print('오류: 쿼리가 비어 있습니다.', file=sys.stderr)
        return 2
    url = validate_url(args.url)
    if url is None:
        print(f'오류: URL 형식이 아닙니다: {args.url} (http/https://호스트 형식 필요)', file=sys.stderr)
        return 2
    snippet = sanitize_field(args.snippet)
    note = sanitize_field(args.note)

    for e in entries:
        if e['query'] == query and _url_key(e['url']) == _url_key(url):
            print(f"오류: 중복 항목입니다 (같은 쿼리+URL, 기존 항목 {e['num']}번)", file=sys.stderr)
            return 2
    if any(_url_key(e['url']) == _url_key(url) for e in entries):
        print('경고: 같은 URL의 항목이 이미 있습니다 (다른 쿼리로 추가합니다)', file=sys.stderr)

    num = (max(e['num'] for e in entries) + 1) if entries else 1
    ts = now_str()
    block = (
        f'\n### {num}. {ts}\n'
        f'- 쿼리: {query}\n'
        f'- URL: {url}\n'
        f'- 스니펫: {snippet}\n'
    )
    if note:
        block += f'- 메모: {note}\n'
    try:
        with path.open('a', encoding='utf-8') as f:
            f.write(block)
    except OSError as e:
        print(f'오류: 로그에 추가할 수 없습니다: {e}', file=sys.stderr)
        return 2
    print(f'항목 {num} 추가: [{query}] {url} ({ts})')
    return 0


def cmd_list(args):
    path = Path(args.logfile)
    loaded = _load_log(path)
    if loaded is None:
        return 2
    topic, entries = loaded
    print(f'주제: {topic} / 항목 {len(entries)}건')
    for e in entries:
        print(f"  {e['num']}. [{e['ts']}] {e['query']} — {e['url']}")
    return 0


def _cell(text: str) -> str:
    """마크다운 표 셀 이스케이프."""
    return text.replace('|', '\\|').replace('\n', ' ')


def _snippet_quote(snippet: str) -> str:
    """스니펫을 스마트 따옴표 인용으로 감싼다(source_checker 대조용).

    스니펫 안의 따옴표는 홑따옴표로 바꿔 인용 구간이 깨지지 않게 한다.
    """
    clean = (snippet.replace('"', "'").replace('“', "'").replace('”', "'")
             .replace('「', "'").replace('」', "'").replace('『', "'").replace('』', "'"))
    return f'“{clean}”'


def cmd_report(args):
    path = Path(args.logfile)
    loaded = _load_log(path)
    if loaded is None:
        return 2
    topic, entries = loaded
    out = Path(args.output) if args.output else path.with_name(
        path.name.replace('.log.md', '') + '.report.md')
    if out.is_dir():
        print(f'오류: 출력 경로가 디렉터리입니다: {out}', file=sys.stderr)
        return 2
    if out.exists() and not args.force:
        print(f'오류: 보고서 파일이 이미 있습니다: {out} (--force로 덮어쓰기)', file=sys.stderr)
        return 2
    if not entries:
        print('경고: 항목이 없는 로그입니다 (빈 스켈레톤을 생성합니다)', file=sys.stderr)
    ts = now_str()
    lines = []
    lines.append(f'# 탐색 보고서: {topic}')
    lines.append('')
    lines.append(f'- 작성: {ts}')
    lines.append(f'- 원본 로그: `{path}`')
    lines.append(f'- 수집 항목: {len(entries)}건')
    lines.append('')
    lines.append('## 요약')
    lines.append('')
    lines.append('<!-- 핵심 결론 3줄 이내로 작성 -->')
    lines.append('')
    lines.append('## 출처 목록')
    lines.append('')
    lines.append('| # | 수집 일시 | 쿼리 | URL |')
    lines.append('|---|---|---|---|')
    for e in entries:
        lines.append(f"| {e['num']} | {_cell(e['ts'])} | {_cell(e['query'])} | {_cell(e['url'])} |")
    if not entries:
        lines.append('| - | - | (항목 없음) | - |')
    lines.append('')
    lines.append('## 발견 사항')
    lines.append('')
    for e in entries:
        lines.append(f"### {e['num']}. {e['query']}")
        lines.append('')
        lines.append(f"- 출처: {e['url']} (수집 {e['ts']})")
        if e['snippet']:
            lines.append(f"- 스니펫: {_snippet_quote(e['snippet'])}")
        if e['note']:
            lines.append(f"- 메모: {e['note']}")
        lines.append('- 분석: <!-- 이 출처가 말하는 바, 신뢰도 평가 -->')
        lines.append('')
    lines.append('## 결론')
    lines.append('')
    lines.append('<!-- 질문에 대한 답과 근거, 남은 불확실성 -->')
    lines.append('')
    lines.append('## 검수 체크리스트')
    lines.append('')
    lines.append('- [ ] 모든 주장에 출처 URL이 붙어 있는가')
    lines.append('- [ ] 인용 문장이 실제 페이지 본문에 있는가 (`source_checker.py` 실행)')
    lines.append('- [ ] 404·리다이렉트 링크가 없는가')
    lines.append('- [ ] 상충하는 출처가 있으면 양쪽을 다뤘는가')
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except OSError as e:
        print(f'오류: 보고서를 쓸 수 없습니다: {e}', file=sys.stderr)
        return 2
    print(f'보고서 스켈레톤 생성: {out} (항목 {len(entries)}건 반영)')
    return 0


def main():
    ap = argparse.ArgumentParser(description='탐색 로그 CLI')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('new', help='탐색 로그 파일 생성')
    p.add_argument('topic', help='탐색 주제')
    p.add_argument('--output', help='출력 파일 경로 (기본: <주제슬러그>-<일시>.log.md)')
    p.add_argument('--dir', help='출력 디렉터리 (기본: 현재 디렉터리)')
    p.add_argument('--author', default='정보탐색부', help='담당 표기 (기본: 정보탐색부)')
    p.add_argument('--force', action='store_true', help='기존 파일 덮어쓰기')
    p.set_defaults(func=cmd_new)

    p = sub.add_parser('add', help='로그에 항목 추가 (일시 자동 기록)')
    p.add_argument('logfile', help='로그 파일 경로')
    p.add_argument('--query', required=True, help='검색 쿼리')
    p.add_argument('--url', required=True, help='출처 URL (http/https://호스트 형식)')
    p.add_argument('--snippet', default='', help='페이지에서 발췌한 스니펫')
    p.add_argument('--note', default='', help='메모 (선택)')
    p.set_defaults(func=cmd_add)

    p = sub.add_parser('list', help='로그 항목 목록 출력')
    p.add_argument('logfile', help='로그 파일 경로')
    p.set_defaults(func=cmd_list)

    p = sub.add_parser('report', help='보고서 스켈레톤(.md) 생성')
    p.add_argument('logfile', help='로그 파일 경로')
    p.add_argument('--output', help='출력 경로 (기본: <로그명>.report.md)')
    p.add_argument('--force', action='store_true', help='기존 보고서 파일 덮어쓰기')
    p.set_defaults(func=cmd_report)

    args = ap.parse_args()
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
