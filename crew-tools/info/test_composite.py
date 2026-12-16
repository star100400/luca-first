#!/usr/bin/env python3
"""test_composite.py — 루루 크루 정보탐색부 강화 검수 복합 테스트

강화 검수 프로토콜(비전검사기 방식):
- 프로그램마다 테스트 변수 10가지를 정한다.
- 10가지 변수를 하나의 복합 문제(테스트 세트)로 만들어 한 번의 실행으로
  전부 걸러내는지 검사한다. 정상 케이스를 섞어 오탐이 없는지도 함께 확인한다.
- 10가지 전부 정확히 잡아내면 통과. 하나라도 놓치거나 오탐하면 FAIL.

외부 네트워크에 의존하지 않도록 로컬 HTTP 서버(127.0.0.1, 임의 포트)를 띄워
200/404/500/리다이렉트/리다이렉트 루프/타임아웃 엔드포인트를 제공한다.

실행: python3 test_composite.py
종료 코드: 0 = 전 변수 통과, 1 = 하나라도 실패
생성 파일: tests/composite-*.md (실행 시 로컬 서버 포트로 재생성),
           tests/composite-work/ (research_log 복합 시나리오 작업 폴더)
"""
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
TESTS = HERE / "tests"
WORK = TESTS / "composite-work"
PY = sys.executable

OK_BODY = (
    "<html><head><title>Example Domain</title></head><body>"
    "<h1>Example Domain</h1>"
    "<p>This domain is for use in documentation examples without needing permission.</p>"
    "<p>정보탐색부는 출처를 검증한다.</p>"
    "</body></html>"
)
NOTFOUND_BODY = (
    "<html><body><h1>Not Found</h1>"
    "<p>이 문장은 404 페이지에만 있는 문장이다.</p>"
    "</body></html>"
)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {
            "/ok": (200, OK_BODY, None),
            "/notfound": (404, NOTFOUND_BODY, None),
            "/error": (500, "<html><body>Server Error</body></html>", None),
            "/redirect": (302, "", "/ok"),
            "/redirect404": (302, "", "/notfound"),
            "/loop": (302, "", "/loop"),
        }
        if self.path == "/slow":
            time.sleep(3)
            self._send(200, OK_BODY)
            return
        status, body, loc = routes.get(self.path, (404, NOTFOUND_BODY, None))
        self._send(status, body, loc)

    def _send(self, status, body, loc=None):
        data = body.encode("utf-8")
        self.send_response(status)
        if loc:
            self.send_header("Location", loc)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def log_message(self, *args):
        pass


def run(cmd, timeout=60):
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=HERE)
    return p.returncode, p.stdout, p.stderr, time.time() - t0


RESULTS = []  # (program, var_id, name, passed, detail)


def record(program, var_id, name, passed, detail):
    RESULTS.append((program, var_id, name, bool(passed), detail))
    mark = "PASS" if passed else "FAIL"
    print(f"[{mark}] {program} {var_id} {name} — {detail}")


# ---------------------------------------------------------------- source_checker

def write_sc_samples(base):
    defects = f"""# 복합 결함 샘플 (결함 + 정상 혼합)

정상 인용: "This domain is for use in documentation examples without needing permission" 출처 {base}/ok
스마트 인용(대소문자 변형): “THIS DOMAIN IS FOR USE IN DOCUMENTATION EXAMPLES”
낫표 정상 인용: 「정보탐색부는 출처를 검증한다」
지어낸 인용: "이 문장은 어떤 출처에도 없는 지어낸 주장이다"
홑따옴표 지어낸 인용: '이 주장도 출처에 존재하지 않는다'
겹꺾쇠 지어낸 인용: «이것도 지어낸 문장이다»
여러 줄 지어낸 인용: "첫째 줄 주장
둘째 줄 주장이다"
404 전용 문장 인용: "이 문장은 404 페이지에만 있는 문장이다"

404 링크: {base}/notfound
500 링크: {base}/error
리다이렉트 링크: {base}/redirect
리다이렉트 후 404: {base}/redirect404
리다이렉트 루프: {base}/loop
타임아웃 링크: {base}/slow

중복 URL 1: {base}/ok
중복 URL 2: [같은 페이지]({base}/ok)
중복 URL 3: {base}/ok

링크 제목: [예시 페이지]({base}/ok "공식 예시 문서 제목")
인라인 코드: `"코드 안의 문자열 리터럴이다"`

깨진 링크1: [스킴 없음](www.example.com/path)
깨진 링크2: [오타 스킴](htps://example.com)
깨진 링크3: [괄호 없음]({base}/ok
깨진 링크4: [빈 링크]()
깨진 링크5: [없는 참조][missing-ref]

정상 상대 링크: [내부 문서](other.md)
정상 참조 링크: [참조 링크][okref]

[okref]: {base}/ok
"""
    pass_doc = f"""# 복합 정상 샘플 (오탐 검사)

정상 인용: "This domain is for use in documentation examples without needing permission" 출처 {base}/ok
스마트 인용(대소문자 변형): “THIS DOMAIN IS FOR USE IN DOCUMENTATION EXAMPLES”
낫표 정상 인용: 「정보탐색부는 출처를 검증한다」
홑따옴표 정상 인용: '정보탐색부는 출처를 검증한다'
겹낫표 정상 인용: 『정보탐색부는 출처를 검증한다』

리다이렉트 링크: {base}/redirect
중복 URL: {base}/ok 그리고 {base}/ok

링크 제목: [예시 페이지]({base}/ok "공식 예시 문서 제목")
인라인 코드: `"문자열 리터럴 예시"`

```text
코드 블록 안 가짜 URL https://invalid.example/fake
"코드 블록 안 가짜 인용이다"
```

정상 상대 링크: [내부 문서](other.md)
앵커 링크: [목차](#section)
메일 링크: [메일](mailto:test@example.com)
정상 참조 링크: [참조 링크][r1]

[r1]: {base}/ok
"""
    nourl = """# URL 없는 샘플

인용만 있다: "This domain is for use in documentation examples without needing permission"
"""
    prose = """# 산문만 있는 샘플

URL도 인용도 없는 일반 문장만 있다. 검증할 출처가 전혀 없다.
"""
    files = {
        "composite-defects.md": defects,
        "composite-pass.md": pass_doc,
        "composite-nourl.md": nourl,
        "composite-prose.md": prose,
        "composite-empty.md": "",
    }
    for name, content in files.items():
        (TESTS / name).write_text(content, encoding="utf-8")


def url_rows(report_text):
    """URL 점검표 행: (상태표시, 원본URL, 최종URL, 리다이렉트, 비고)"""
    rows = []
    in_section = False
    for line in report_text.splitlines():
        if line.startswith("## URL 점검"):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if in_section and line.startswith("|") and "---" not in line and "상태" not in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5:
                rows.append(cells)
    return rows


def quote_rows(report_text):
    rows = []
    in_section = False
    for line in report_text.splitlines():
        if line.startswith("## 인용 문장 대조"):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if in_section and line.startswith("|") and "---" not in line and "결과" not in line:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 4:
                rows.append(cells)
    return rows


def section_text(report_text, heading):
    out, in_section = [], False
    for line in report_text.splitlines():
        if line.startswith("## "):
            in_section = heading in line
            continue
        if in_section:
            out.append(line)
    return "\n".join(out)


def check_source_checker(base):
    prog = "source_checker"
    write_sc_samples(base)

    rep = TESTS / "composite-defects.report.md"
    rc, out, err, elapsed = run(
        [PY, "source_checker.py", "tests/composite-defects.md",
         "--report", "tests/composite-defects.report.md", "--timeout", "1"])
    rep_text = rep.read_text(encoding="utf-8") if rep.is_file() else ""
    urows = url_rows(rep_text)
    qrows = quote_rows(rep_text)

    def urow(url_suffix):
        for r in urows:
            if r[1].endswith(url_suffix):
                return r
        return None

    def qrow(substr):
        for r in qrows:
            if substr in r[1]:
                return r
        return None

    # SC1: 404/500 HTTP 오류 탐지
    r404, r500 = urow("/notfound"), urow("/error")
    ok = (rc == 1 and r404 and "❌" in r404[0] and "404" in r404[0]
          and r500 and "❌" in r500[0] and "500" in r500[0])
    record(prog, "SC1", "404·500 URL 탐지", ok,
           f"exit={rc}, 404행={r404[0] if r404 else '없음'}, 500행={r500[0] if r500 else '없음'}")

    # SC2: 리다이렉트 (정상 통과+기록 / 404행선·루프 실패)
    rred, rred404, rloop = urow("/redirect"), urow("/redirect404"), urow("/loop")
    ok = (rred and "✅" in rred[0] and rred[2].endswith("/ok") and "302" in rred[3]
          and rred404 and "❌" in rred404[0]
          and rloop and "❌" in rloop[0])
    record(prog, "SC2", "리다이렉트 처리(정상 기록·404행선·루프 실패)", ok,
           f"정상={rred}, 404행선={rred404[0] if rred404 else '없음'}, 루프={rloop[0] if rloop else '없음'}")

    # SC3: 지어낸 인용 탐지 (404 페이지에만 있는 문장 포함)
    qfab = qrow("지어낸 주장")
    q404only = qrow("404 페이지에만")
    ok = (qfab and "출처에 없는 주장" in qfab[0]
          and q404only and "출처에 없는 주장" in q404only[0])
    record(prog, "SC3", "지어낸 인용 탐지(404 전용 문장 포함)", ok,
           f"지어낸={qfab[0] if qfab else '없음'}, 404전용={q404only[0] if q404only else '없음'}")

    # SC4: 정상 인용 무오탐 (복합 결함 파일 내 정상 인용 + 정상 파일 전체 통과)
    qgenuine = qrow("This domain is for use")
    qsmart = qrow("THIS DOMAIN IS FOR USE")
    qnat = qrow("정보탐색부는 출처를 검증한다")
    rep2 = TESTS / "composite-pass.report.md"
    rc2, out2, err2, _ = run(
        [PY, "source_checker.py", "tests/composite-pass.md",
         "--report", "tests/composite-pass.report.md", "--timeout", "5"])
    ok = (qgenuine and "✅" in qgenuine[0] and qsmart and "✅" in qsmart[0]
          and qnat and "✅" in qnat[0] and rc2 == 0)
    record(prog, "SC4", "정상 인용 무오탐(링크제목·코드·상대링크 포함 정상 파일 통과)", ok,
           f"정상인용={qgenuine[0] if qgenuine else '없음'}, 스마트={qsmart[0] if qsmart else '없음'}, "
           f"낫표={qnat[0] if qnat else '없음'}, 정상파일 exit={rc2}")

    # SC5: URL 없음 (인용만 존재 → 검증 불가 실패)
    rc5, out5, err5, _ = run(
        [PY, "source_checker.py", "tests/composite-nourl.md",
         "--report", "tests/composite-nourl.report.md", "--timeout", "5"])
    rep5 = (TESTS / "composite-nourl.report.md").read_text(encoding="utf-8")
    ok = rc5 == 1 and "URL 없음" in rep5
    record(prog, "SC5", "URL 없음(인용만 존재) 검증 불가 실패", ok, f"exit={rc5}")

    # SC6: 깨진 마크다운 링크 탐지
    broken = section_text(rep_text, "깨진 링크")
    markers = ["www.example.com", "htps://", "괄호 없음", "빈 링크", "missing-ref"]
    found = [m for m in markers if m in broken]
    rep2_text = rep2.read_text(encoding="utf-8") if rep2.is_file() else ""
    broken2 = section_text(rep2_text, "깨진 링크")
    no_false = ("other.md" not in broken2 and "#section" not in broken2
                and "mailto" not in broken2)
    ok = rc == 1 and len(found) == len(markers) and no_false
    record(prog, "SC6", "깨진 마크다운 링크 탐지(스킴없음·오타·괄호없음·빈링크·없는참조)", ok,
           f"탐지={found}, 정상파일 오탐없음={no_false}")

    # SC7: 중복 URL 1회만 검사
    ok_rows = [r for r in urows if r[1] == f"{base}/ok"]
    ok = len(ok_rows) == 1
    record(prog, "SC7", "중복 URL 1회만 검사", ok, f"/ok 행 수={len(ok_rows)} (본문에 4회 등장)")

    # SC8: 타임아웃 탐지 (행 걸리지 않음)
    rslow = urow("/slow")
    ok = rslow and "❌" in rslow[0] and "타임아웃" in rslow[4] and elapsed < 20
    record(prog, "SC8", "타임아웃 탐지", ok,
           f"행={rslow}, 전체 실행 {elapsed:.1f}초")

    # SC9: 비표준 따옴표 (홑따옴표·«»·여러 줄 지어낸 인용 탐지)
    qsingle = qrow("이 주장도 출처에")
    qguill = qrow("이것도 지어낸")
    qmulti = qrow("첫째 줄 주장")
    ok = (qsingle and "출처에 없는 주장" in qsingle[0]
          and qguill and "출처에 없는 주장" in qguill[0]
          and qmulti and "출처에 없는 주장" in qmulti[0])
    record(prog, "SC9", "비표준 따옴표 탐지(홑따옴표·«»·여러 줄)", ok,
           f"홑={qsingle[0] if qsingle else '없음'}, «»={qguill[0] if qguill else '없음'}, "
           f"여러줄={qmulti[0] if qmulti else '없음'}")

    # SC10: 빈 파일·검증 대상 없는 파일 공허 통과 금지 (+없는 파일 exit 2)
    rc10a, _, _, _ = run([PY, "source_checker.py", "tests/composite-empty.md",
                          "--report", "tests/composite-empty.report.md"])
    rc10b, _, _, _ = run([PY, "source_checker.py", "tests/composite-prose.md",
                          "--report", "tests/composite-prose.report.md"])
    rc10c, _, _, _ = run([PY, "source_checker.py", "tests/no-such-file.md"])
    ok = rc10a == 1 and rc10b == 1 and rc10c == 2
    record(prog, "SC10", "빈 파일·검증대상 없음 실패, 없는 파일 exit 2", ok,
           f"빈파일 exit={rc10a}, 산문만 exit={rc10b}, 없는파일 exit={rc10c}")


# ---------------------------------------------------------------- research_log

def rl(*args):
    return run([PY, "research_log.py", *args])


def entry_count(logpath):
    rc, out, err, _ = rl("list", str(logpath))
    if rc != 0:
        return -1
    import re
    m = re.search(r"항목 (\d+)건", out)
    return int(m.group(1)) if m else -1


def check_research_log(base):
    prog = "research_log"
    if WORK.exists():
        import shutil
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    log = WORK / "composite.log.md"
    missing = WORK / "no-such.log.md"

    # RL1: 없는 로그 파일 add/list/report
    rc_a, _, _, _ = rl("add", str(missing), "--query", "q", "--url", f"{base}/ok")
    rc_l, _, _, _ = rl("list", str(missing))
    rc_r, _, _, _ = rl("report", str(missing))
    ok = rc_a == 2 and rc_l == 2 and rc_r == 2 and not missing.exists()
    record(prog, "RL1", "없는 로그 파일 add/list/report exit 2", ok,
           f"add={rc_a}, list={rc_l}, report={rc_r}, 파일생성안됨={not missing.exists()}")

    # 기본 로그 생성 (이후 변수들의 전제)
    rc_new, out_new, _, _ = rl("new", "복합 검수 주제", "--output", str(log), "--author", "검수담당")
    assert rc_new == 0, f"전제 실패: new exit={rc_new} {out_new}"

    # RL2: 빈 쿼리·빈 URL·빈 주제 거부
    rc_t1, _, _, _ = rl("new", "", "--output", str(WORK / "empty-topic.log.md"))
    rc_t2, _, _, _ = rl("new", "   ", "--output", str(WORK / "blank-topic.log.md"))
    before = log.read_text(encoding="utf-8")
    rc_q, _, _, _ = rl("add", str(log), "--query", "", "--url", f"{base}/ok")
    rc_q2, _, _, _ = rl("add", str(log), "--query", "   ", "--url", f"{base}/ok")
    rc_u, _, _, _ = rl("add", str(log), "--query", "정상 쿼리", "--url", "")
    unchanged = log.read_text(encoding="utf-8") == before
    ok = rc_t1 == 2 and rc_t2 == 2 and rc_q == 2 and rc_q2 == 2 and rc_u == 2 and unchanged
    record(prog, "RL2", "빈 주제·빈 쿼리·빈 URL 거부(로그 무변경)", ok,
           f"주제빈={rc_t1}, 주제공백={rc_t2}, 쿼리빈={rc_q}, 쿼리공백={rc_q2}, URL빈={rc_u}, 무변경={unchanged}")

    # RL3: URL 형식 오류 거부
    bad_urls = ["www.example.com", "https://", "https://exa mple.com",
                "ftp://example.com", "htps://example.com", "example.com/path"]
    rcs = []
    for bu in bad_urls:
        rc_b, _, _, _ = rl("add", str(log), "--query", "형식 검사", "--url", bu)
        rcs.append(rc_b)
    unchanged = log.read_text(encoding="utf-8") == before
    ok = all(r == 2 for r in rcs) and unchanged
    record(prog, "RL3", "URL 형식 오류 거부(경고만으로 통과 금지)", ok,
           f"exit들={rcs}, 무변경={unchanged}")

    # 정상 항목 2건 추가 (RL4 이후 전제)
    rc1, _, _, _ = rl("add", str(log), "--query", "example 도메인 용도",
                      "--url", f"{base}/ok",
                      "--snippet", "This domain is for use in documentation examples without needing permission.")
    rc2, _, _, _ = rl("add", str(log), "--query", "리다이렉트 동작",
                      "--url", f"{base}/redirect", "--snippet", "정보탐색부는 출처를 검증한다.")
    assert rc1 == 0 and rc2 == 0, "전제 실패: 정상 add"

    # RL4: 중복 항목 거부 (같은 쿼리+URL), 같은 URL 다른 쿼리는 허용
    rc_dup, _, _, _ = rl("add", str(log), "--query", "example 도메인 용도",
                         "--url", f"{base}/ok")
    cnt_after_dup = entry_count(log)
    rc_same_url, _, _, _ = rl("add", str(log), "--query", "다른 관점 재확인",
                              "--url", f"{base}/ok")
    cnt_after_same = entry_count(log)
    ok = rc_dup == 2 and cnt_after_dup == 2 and rc_same_url == 0 and cnt_after_same == 3
    record(prog, "RL4", "중복 항목(같은 쿼리+URL) 거부, 같은 URL 다른 쿼리 허용", ok,
           f"중복 exit={rc_dup}(건수 {cnt_after_dup}), 다른쿼리 exit={rc_same_url}(건수 {cnt_after_same})")

    # RL5: 중복 생성 방지
    before5 = log.read_text(encoding="utf-8")
    rc5, _, _, _ = rl("new", "덮어쓰기 시도", "--output", str(log))
    preserved = log.read_text(encoding="utf-8") == before5
    log2 = WORK / "force.log.md"
    rl("new", "force 대상", "--output", str(log2))
    rc5f, _, _, _ = rl("new", "force 대상2", "--output", str(log2), "--force")
    ok = rc5 == 2 and preserved and rc5f == 0
    record(prog, "RL5", "중복 생성 방지(--force 없이 거부·원본 보존)", ok,
           f"거부 exit={rc5}, 보존={preserved}, --force exit={rc5f}")

    # RL6: report 생성 + 덮어쓰기 방지 + 표/인용 이스케이프
    rc_pipe, _, _, _ = rl("add", str(log), "--query", "파이프|포함 쿼리",
                          "--url", f"{base}/ok?x=1",
                          "--snippet", '그는 "검증" 이라고 말했다')
    report = WORK / "composite.report.md"
    rc6, out6, _, _ = rl("report", str(log), "--output", str(report))
    rep_text = report.read_text(encoding="utf-8") if report.is_file() else ""
    has_table = "## 출처 목록" in rep_text and "example 도메인 용도" in rep_text
    has_checklist = "검수 체크리스트" in rep_text
    pipe_escaped = "파이프\\|포함" in rep_text
    snippet_safe = '그는 "검증" 이라고 말했다' not in rep_text and "검증" in rep_text
    before6 = rep_text
    rc6b, _, _, _ = rl("report", str(log), "--output", str(report))
    preserved6 = report.read_text(encoding="utf-8") == before6
    rc6c, _, _, _ = rl("report", str(log), "--output", str(report), "--force")
    ok = (rc6 == 0 and has_table and has_checklist and pipe_escaped and snippet_safe
          and rc6b == 2 and preserved6 and rc6c == 0)
    record(prog, "RL6", "report 생성(표·체크리스트·이스케이프)+덮어쓰기 방지", ok,
           f"생성={rc6}, 표={has_table}, 체크리스트={has_checklist}, 파이프이스케이프={pipe_escaped}, "
           f"스니펫따옴표안전={snippet_safe}, 재실행거부={rc6b}(보존={preserved6}), --force={rc6c}")

    # RL7: 로그 형식이 아닌 파일 거부
    notlog = WORK / "notlog.md"
    notlog.write_text("# 그냥 문서\n\n로그 헤더가 없다.\n", encoding="utf-8")
    emptyf = WORK / "empty.log.md"
    emptyf.write_text("", encoding="utf-8")
    rc7a, _, _, _ = rl("add", str(notlog), "--query", "q", "--url", f"{base}/ok")
    rc7b, _, _, _ = rl("list", str(notlog))
    rc7c, _, _, _ = rl("report", str(emptyf))
    rc7d, _, _, _ = rl("list", str(emptyf))
    ok = rc7a == 2 and rc7b == 2 and rc7c == 2 and rc7d == 2
    record(prog, "RL7", "로그 형식 아닌 파일(헤더 없음·빈 파일) 거부", ok,
           f"add={rc7a}, list={rc7b}, report(빈)={rc7c}, list(빈)={rc7d}")

    # RL8: 깨진 항목 탐지 (URL 누락, 중복 번호)
    broken1 = WORK / "broken-missing-url.log.md"
    broken1.write_text(
        "# 탐색 로그: 깨진 로그\n\n- 생성: 2026-12-16 00:00:00 KST\n- 담당: 검수\n- 상태: 진행 중\n\n## 항목\n\n"
        "### 1. 2026-12-16 00:00:00 KST\n- 쿼리: URL 없는 항목\n- 스니펫: 없음\n",
        encoding="utf-8")
    broken2 = WORK / "broken-dup-num.log.md"
    broken2.write_text(
        "# 탐색 로그: 번호 중복\n\n- 생성: 2026-12-16 00:00:00 KST\n- 담당: 검수\n- 상태: 진행 중\n\n## 항목\n\n"
        "### 1. 2026-12-16 00:00:00 KST\n- 쿼리: 첫째\n- URL: https://example.com\n\n"
        "### 1. 2026-12-16 00:01:00 KST\n- 쿼리: 둘째\n- URL: https://example.org\n",
        encoding="utf-8")
    rc8a, _, err8a, _ = rl("list", str(broken1))
    rc8b, _, err8b, _ = rl("report", str(broken1), "--output", str(WORK / "b1.report.md"))
    rc8c, _, err8c, _ = rl("list", str(broken2))
    rc8d, _, _, _ = rl("add", str(broken1), "--query", "추가 시도", "--url", f"{base}/ok")
    ok = rc8a == 2 and rc8b == 2 and rc8c == 2 and rc8d == 2
    record(prog, "RL8", "깨진 항목 탐지(URL 누락·중복 번호)", ok,
           f"list(URL누락)={rc8a}, report={rc8b}, list(번호중복)={rc8c}, add(깨진로그)={rc8d}")

    # RL9: 개행 주입 방지 (가짜 항목/필드 삽입 차단)
    cnt_before = entry_count(log)
    evil_query = "정상 쿼리\n### 99. 가짜 항목\n- 쿼리: 가짜쿼리\n- URL: https://evil.example"
    rc9, _, _, _ = rl("add", str(log), "--query", evil_query,
                      "--url", f"{base}/ok?injection=1",
                      "--snippet", "첫 줄\n둘째 줄 스니펫")
    cnt_after = entry_count(log)
    log_text = log.read_text(encoding="utf-8")
    # 개행이 공백으로 바뀌면 "### 99."는 쿼리 줄 중간에 남을 수 있으나,
    # 줄 시작에 항목 헤더로 서지 못하면 가짜 항목이 되지 못한다(파싱 무결성).
    import re as _re
    no_fake_entry = _re.search(r"(?m)^### 99\.", log_text) is None
    no_fake_url_field = "\n- URL: https://evil.example" not in log_text
    rc9l, out9l, _, _ = rl("list", str(log))
    ok = (rc9 == 0 and cnt_after == cnt_before + 1 and no_fake_entry
          and no_fake_url_field and "가짜쿼리" not in out9l.split("—")[-1])
    record(prog, "RL9", "개행 주입 방지(가짜 항목·필드 삽입 차단)", ok,
           f"add={rc9}, 건수 {cnt_before}→{cnt_after}, 가짜항목없음={no_fake_entry}, 가짜URL필드없음={no_fake_url_field}")

    # RL10: 정상 흐름 무오탐 (new→add→list→report→source_checker 통과, 번호·KST)
    flow_log = WORK / "flow.log.md"
    rc10n, _, _, _ = rl("new", "정상 흐름 주제", "--output", str(flow_log), "--author", "테오")
    rc10a, _, _, _ = rl("add", str(flow_log), "--query", "도메인 용도",
                        "--url", f"{base}/ok",
                        "--snippet", "This domain is for use in documentation examples without needing permission.")
    rc10b, _, _, _ = rl("add", str(flow_log), "--query", "출처 검증",
                        "--url", f"{base}/redirect",
                        "--snippet", "정보탐색부는 출처를 검증한다.")
    rc10l, out10l, _, _ = rl("list", str(flow_log))
    flow_report = WORK / "flow.report.md"
    rc10r, _, _, _ = rl("report", str(flow_log), "--output", str(flow_report))
    rc10s, out10s, _, _ = run([PY, "source_checker.py", str(flow_report),
                               "--report", str(WORK / "flow.source-report.md"), "--timeout", "5"])
    flow_text = flow_log.read_text(encoding="utf-8")
    sequential = "### 1." in flow_text and "### 2." in flow_text
    kst = "KST" in out10l
    ok = (rc10n == 0 and rc10a == 0 and rc10b == 0 and rc10l == 0 and rc10r == 0
          and rc10s == 0 and sequential and kst)
    record(prog, "RL10", "정상 흐름 무오탐(new→add→list→report→source_checker 통과)", ok,
           f"new={rc10n}, add={rc10a}/{rc10b}, list={rc10l}, report={rc10r}, "
           f"source_checker={rc10s}, 순차번호={sequential}, KST={kst}")


def main():
    TESTS.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    print(f"로컬 테스트 서버: {base}")
    try:
        check_source_checker(base)
        check_research_log(base)
    finally:
        server.shutdown()

    print()
    print("=" * 70)
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r[3])
    for prog in ("source_checker", "research_log"):
        sub = [r for r in RESULTS if r[0] == prog]
        sp = sum(1 for r in sub if r[3])
        print(f"{prog}: {sp}/{len(sub)} 변수 통과")
    print(f"전체: {passed}/{total}")
    fails = [r for r in RESULTS if not r[3]]
    if fails:
        print("실패 변수:")
        for prog, vid, name, _, detail in fails:
            print(f"  - {prog} {vid} {name}: {detail}")
        print("판정: FAIL (강화 후 복합 문제 전체 재검사 필요)")
        return 1
    print("판정: PASS (전 변수 통과)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
