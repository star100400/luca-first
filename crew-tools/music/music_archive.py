#!/usr/bin/env python3
"""music_archive.py — 곡 메타데이터 아카이브 + SNS 문구/릴리즈 킷 자동 생성 CLI.

SQLite에 곡 메타데이터(제목·장르·가사 요약·프롬프트·제작일·링크)를 등록·조회하고,
등록된 곡으로 SNS 소개 문구·해시태그·릴리즈 킷을 자동 생성한다.

사용 예:
  python3 music_archive.py add --title "별빛 원정대" --genre "K-pop" --prompt "upbeat k-pop, female vocal" --lyrics-summary "별을 향한 모험" --date 2026-12-16 --link "https://suno.com/..."
  python3 music_archive.py list
  python3 music_archive.py show 1
  python3 music_archive.py search 별빛
  python3 music_archive.py sns 1 --platform instagram
  python3 music_archive.py release-kit 1 --out release_1.md
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

BPM_MIN, BPM_MAX = 30, 300


def like_escape(s):
    """LIKE 와일드카드(%, _)를 리터럴로 이스케이프한다 (ESCAPE '\\'와 함께 사용)."""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

DEFAULT_DB = Path(__file__).resolve().parent / "music_archive.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    genre TEXT NOT NULL DEFAULT '',
    lyrics_summary TEXT NOT NULL DEFAULT '',
    lyrics TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    mood TEXT NOT NULL DEFAULT '',
    bpm INTEGER,
    created_date TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    artist TEXT NOT NULL DEFAULT '루루 크루',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

GENRE_HASHTAGS = {
    "k-pop": ["#Kpop", "#케이팝", "#아이돌"],
    "kpop": ["#Kpop", "#케이팝", "#아이돌"],
    "ballad": ["#발라드", "#감성", "#Ballad"],
    "발라드": ["#발라드", "#감성", "#Ballad"],
    "rock": ["#록", "#Rock", "#밴드"],
    "록": ["#록", "#Rock", "#밴드"],
    "j-pop": ["#Jpop", "#제이팝"],
    "anime": ["#애니메이션", "#AnimeSong", "#이세계"],
    "애니": ["#애니메이션", "#AnimeSong", "#이세계"],
    "ost": ["#OST", "#사운드트랙"],
    "hip-hop": ["#힙합", "#HipHop", "#랩"],
    "힙합": ["#힙합", "#HipHop", "#랩"],
    "electronic": ["#일렉트로닉", "#EDM", "#Electronic"],
    "edm": ["#EDM", "#일렉트로닉", "#Electronic"],
    "jazz": ["#재즈", "#Jazz"],
    "재즈": ["#재즈", "#Jazz"],
    "folk": ["#포크", "#어쿠스틱", "#Folk"],
    "lofi": ["#LoFi", "#로파이", "#공부음악"],
    "로파이": ["#LoFi", "#로파이", "#공부음악"],
}
BASE_HASHTAGS = ["#루루크루", "#AI음악", "#Suno", "#신곡", "#음악추천"]
MOOD_HASHTAGS = {
    "신나는": "#신나는", "upbeat": "#신나는", "감성": "#감성", "슬픈": "#슬픈노래",
    "몽환": "#몽환적", "dreamy": "#몽환적", "모험": "#모험", "adventure": "#모험",
    "희망": "#희망", "hopeful": "#희망", "밤": "#밤감성", "night": "#밤감성",
    "별": "#별빛", "star": "#별빛", "사랑": "#사랑노래", "love": "#사랑노래",
}


def connect(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    conn.commit()
    return conn


def row_to_dict(row):
    return dict(row) if row else None


def make_hashtags(song):
    tags = list(BASE_HASHTAGS)
    genre_low = (song.get("genre") or "").lower()
    for key, vals in GENRE_HASHTAGS.items():
        if key in genre_low:
            tags.extend(vals)
    text = " ".join(str(song.get(k, "")) for k in ("title", "lyrics_summary", "prompt", "mood")).lower()
    for key, tag in MOOD_HASHTAGS.items():
        if key in text and tag not in tags:
            tags.append(tag)
    # 제목 해시태그
    title_tag = "#" + re.sub(r"[^0-9A-Za-z가-힣]", "", song.get("title", ""))
    if len(title_tag) > 1:
        tags.insert(0, title_tag)
    # 중복 제거(순서 유지)
    seen, out = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t); out.append(t)
    return out


def sns_text(song, platform="instagram"):
    title = song["title"]; genre = song.get("genre") or "음악"
    summary = song.get("lyrics_summary") or "새로운 이야기가 담긴 곡"
    link = song.get("link") or ""
    artist = song.get("artist") or "루루 크루"
    tags = " ".join(make_hashtags(song))
    if platform == "twitter":
        body = f"🎵 {artist} 신곡 「{title}」 공개!\n{summary}\n장르: {genre}\n{('듣기: ' + link) if link else ''}\n{tags}"
        return body.strip()[:280] if len(body.strip()) > 280 else body.strip()
    if platform == "youtube":
        return (f"🎵 {artist} - {title} | Official Audio\n\n"
                f"{summary}\n\n장르: {genre}\n제작일: {song.get('created_date') or '-'}\n"
                f"{('Suno 링크: ' + link) if link else ''}\n\n"
                f"구독과 좋아요는 큰 힘이 됩니다 ⭐\n\n{tags}\n\n"
                f"#Shorts #음악")
    if platform == "tiktok":
        return f"이 노래 어때? 🎧 「{title}」 — {summary} {tags} #fyp #노래추천"
    # instagram (기본)
    return (f"⭐ 신곡 공개 ⭐\n\n"
            f"「{title}」 — {artist}\n\n"
            f"{summary}\n\n"
            f"장르: {genre}\n"
            f"{('🎧 듣기: ' + link + chr(10)) if link else ''}"
            f"\n마음에 들었다면 저장해두고 다시 들어줘!\n\n{tags}")


def release_kit_md(song):
    tags = make_hashtags(song)
    title = song["title"]
    lines = []
    lines.append(f"# 릴리즈 킷 — 「{title}」")
    lines.append("")
    lines.append(f"- 아티스트: {song.get('artist') or '루루 크루'}")
    lines.append(f"- 장르: {song.get('genre') or '-'}")
    lines.append(f"- 제작일: {song.get('created_date') or '-'}")
    if song.get("bpm"):
        lines.append(f"- BPM: {song['bpm']}")
    if song.get("mood"):
        lines.append(f"- 분위기: {song['mood']}")
    lines.append(f"- 링크: {song.get('link') or '(미등록)'}")
    lines.append("")
    lines.append("## 한 줄 소개")
    lines.append(song.get("lyrics_summary") or "(가사 요약 미등록)")
    lines.append("")
    lines.append("## 곡 소개 (보도자료용)")
    lines.append(
        f"{song.get('artist') or '루루 크루'}의 신곡 「{title}」은(는) "
        f"{song.get('genre') or '음악'} 장르의 곡으로, {song.get('lyrics_summary') or '새로운 이야기'}을(를) 담았다. "
        f"AI 음악 제작 도구 Suno를 활용해 제작되었으며, 루루 크루 음악·콘텐츠부가 기획·검수를 맡았다."
    )
    lines.append("")
    lines.append("## 제작 프롬프트 (Suno 스타일 태그)")
    lines.append(f"```\n{song.get('prompt') or '(미등록)'}\n```")
    lines.append("")
    if song.get("lyrics"):
        lines.append("## 가사")
        lines.append("```")
        lines.append(song["lyrics"])
        lines.append("```")
        lines.append("")
    lines.append("## SNS 소개 문구")
    lines.append("### Instagram")
    lines.append("```")
    lines.append(sns_text(song, "instagram"))
    lines.append("```")
    lines.append("### YouTube")
    lines.append("```")
    lines.append(sns_text(song, "youtube"))
    lines.append("```")
    lines.append("### X (Twitter)")
    lines.append("```")
    lines.append(sns_text(song, "twitter"))
    lines.append("```")
    lines.append("### TikTok")
    lines.append("```")
    lines.append(sns_text(song, "tiktok"))
    lines.append("```")
    lines.append("")
    lines.append("## 해시태그")
    lines.append(" ".join(tags))
    lines.append("")
    lines.append("## 크레딧")
    lines.append("- 기획/제작: 루루 크루 음악·콘텐츠부 (부서장 리라)")
    lines.append("- 제작 도구: Suno")
    lines.append("- 검수: suno_checker.py 사전 검수 통과 기준")
    if song.get("notes"):
        lines.append("")
        lines.append("## 비고")
        lines.append(song["notes"])
    lines.append("")
    lines.append(f"---\n생성: music_archive.py (곡 ID {song['id']})")
    return "\n".join(lines) + "\n"


def get_song(conn, song_id):
    cur = conn.execute("SELECT * FROM songs WHERE id = ?", (song_id,))
    row = cur.fetchone()
    return row_to_dict(row)


def cmd_add(conn, args):
    title = (args.title or "").strip()
    if not title:
        print("오류: 곡 제목(--title)이 비어 있습니다.", file=sys.stderr)
        return 2
    created = args.date or date.today().isoformat()
    try:
        parsed = datetime.strptime(created, "%Y-%m-%d")
        if parsed.strftime("%Y-%m-%d") != created:
            raise ValueError
    except ValueError:
        print(f"오류: 제작일 형식이 잘못됐습니다: '{created}' (YYYY-MM-DD, 실제 날짜여야 합니다)", file=sys.stderr)
        return 2
    if args.bpm is not None and not (BPM_MIN <= args.bpm <= BPM_MAX):
        print(f"오류: BPM은 {BPM_MIN}~{BPM_MAX} 범위여야 합니다: {args.bpm}", file=sys.stderr)
        return 2
    if not args.allow_duplicate:
        dup = conn.execute(
            "SELECT id FROM songs WHERE title = ? AND created_date = ?", (title, created)).fetchone()
        if dup:
            print(f"오류: 동일 제목·제작일 곡이 이미 등록되어 있습니다 (ID {dup[0]} 「{title}」, {created}). "
                  f"의도한 재등록이면 --allow-duplicate를 쓰세요.", file=sys.stderr)
            return 2
    lyrics = args.lyrics or ""
    if args.lyrics_file:
        p = Path(args.lyrics_file)
        if not p.exists():
            print(f"오류: 가사 파일을 찾을 수 없습니다: {p}", file=sys.stderr)
            return 2
        lyrics = p.read_text(encoding="utf-8")
    summary = args.lyrics_summary or ""
    if not summary and lyrics:
        # 가사에서 첫 비어있지 않은 줄 2개를 요약으로 자동 생성
        cand = [l.strip() for l in lyrics.splitlines() if l.strip() and not l.strip().startswith("[")]
        summary = " ".join(cand[:2])[:120]
    cur = conn.execute(
        "INSERT INTO songs (title, genre, lyrics_summary, lyrics, prompt, mood, bpm, created_date, link, artist, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (title, args.genre, summary, lyrics, args.prompt, args.mood, args.bpm, created, args.link, args.artist, args.notes),
    )
    conn.commit()
    sid = cur.lastrowid
    if args.json:
        # 자동화 연동을 위해 stdout에는 순수 JSON만 출력한다
        print(json.dumps(get_song(conn, sid), ensure_ascii=False, indent=2))
    else:
        print(f"등록 완료: ID {sid} — 「{title}」 ({args.genre}, {created})")
    return 0


def cmd_list(conn, args):
    if args.limit is not None and args.limit <= 0:
        print(f"오류: --limit은 1 이상이어야 합니다: {args.limit}", file=sys.stderr)
        return 2
    q = "SELECT * FROM songs ORDER BY created_date DESC, id DESC"
    params = []
    if args.genre:
        q = "SELECT * FROM songs WHERE genre LIKE ? ESCAPE '\\' ORDER BY created_date DESC, id DESC"
        params = [f"%{like_escape(args.genre)}%"]
    rows = [row_to_dict(r) for r in conn.execute(q, params).fetchall()]
    if args.limit:
        rows = rows[: args.limit]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print("등록된 곡이 없습니다. add 명령으로 등록하세요.")
        return 0
    print(f"{'ID':>4}  {'제목':<24} {'장르':<16} {'제작일':<12} 링크")
    print("-" * 90)
    for r in rows:
        print(f"{r['id']:>4}  {r['title'][:24]:<24} {(r['genre'] or '-')[:16]:<16} {(r['created_date'] or '-'):<12} {r['link'] or '-'}")
    print(f"\n총 {len(rows)}곡")
    return 0


def cmd_show(conn, args):
    song = get_song(conn, args.id)
    if not song:
        print(f"오류: ID {args.id} 곡을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(song, ensure_ascii=False, indent=2))
        return 0
    print(f"ID {song['id']} — 「{song['title']}」")
    print(f"  아티스트: {song['artist']}")
    print(f"  장르: {song['genre'] or '-'}")
    print(f"  제작일: {song['created_date'] or '-'}")
    print(f"  분위기: {song['mood'] or '-'}  BPM: {song['bpm'] or '-'}")
    print(f"  가사 요약: {song['lyrics_summary'] or '-'}")
    print(f"  프롬프트: {song['prompt'] or '-'}")
    print(f"  링크: {song['link'] or '-'}")
    if song["notes"]:
        print(f"  비고: {song['notes']}")
    print(f"  등록 시각: {song['created_at']}")
    return 0


def cmd_search(conn, args):
    kw = f"%{like_escape(args.keyword)}%"
    rows = [row_to_dict(r) for r in conn.execute(
        "SELECT * FROM songs WHERE title LIKE ? ESCAPE '\\' OR genre LIKE ? ESCAPE '\\' "
        "OR lyrics_summary LIKE ? ESCAPE '\\' OR prompt LIKE ? ESCAPE '\\' OR mood LIKE ? ESCAPE '\\' "
        "ORDER BY created_date DESC, id DESC", (kw, kw, kw, kw, kw)).fetchall()]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print(f"'{args.keyword}' 검색 결과 없음")
        return 0
    print(f"'{args.keyword}' 검색 결과 {len(rows)}건:")
    for r in rows:
        print(f"  ID {r['id']} — 「{r['title']}」 ({r['genre']}, {r['created_date']}) {r['lyrics_summary'][:50]}")
    return 0


def cmd_delete(conn, args):
    song = get_song(conn, args.id)
    if not song:
        print(f"오류: ID {args.id} 곡을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    if not args.yes:
        try:
            ans = input(f"ID {args.id} 「{song['title']}」를 삭제할까요? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("취소됨 (입력이 없어 삭제하지 않았습니다)")
            return 0
        if ans not in ("y", "yes"):
            print("취소됨")
            return 0
    conn.execute("DELETE FROM songs WHERE id = ?", (args.id,))
    conn.commit()
    print(f"삭제 완료: ID {args.id} 「{song['title']}」")
    return 0


def cmd_sns(conn, args):
    song = get_song(conn, args.id)
    if not song:
        print(f"오류: ID {args.id} 곡을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    platforms = ["instagram", "youtube", "twitter", "tiktok"] if args.platform == "all" else [args.platform]
    for pf in platforms:
        print(f"===== {pf} =====")
        print(sns_text(song, pf))
        print()
    print("해시태그:", " ".join(make_hashtags(song)))
    return 0


def cmd_release_kit(conn, args):
    song = get_song(conn, args.id)
    if not song:
        print(f"오류: ID {args.id} 곡을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    md = release_kit_md(song)
    if args.out:
        out = Path(args.out)
        if out.is_dir() or args.out.endswith("/"):
            out.mkdir(parents=True, exist_ok=True)
            safe = re.sub(r"[^\w가-힣-]+", "_", song["title"])
            out = out / f"release_kit_{song['id']}_{safe}.md"
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"릴리즈 킷 저장: {out}")
    print(md)
    return 0


def cmd_stats(conn, args):
    total = conn.execute("SELECT COUNT(*) FROM songs").fetchone()[0]
    by_genre = conn.execute("SELECT genre, COUNT(*) c FROM songs GROUP BY genre ORDER BY c DESC").fetchall()
    print(f"총 곡 수: {total}")
    for g, c in by_genre:
        print(f"  {g or '(미분류)'}: {c}곡")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="곡 메타데이터 아카이브 + SNS/릴리즈 킷 생성 CLI")
    p.add_argument("--db", default=str(DEFAULT_DB), help=f"SQLite DB 경로 (기본: {DEFAULT_DB})")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="곡 등록")
    a.add_argument("--title", required=True, help="곡 제목")
    a.add_argument("--genre", default="", help="장르")
    a.add_argument("--lyrics-summary", default="", help="가사 요약")
    a.add_argument("--lyrics", default="", help="가사 전문 (문자열)")
    a.add_argument("--lyrics-file", default=None, help="가사 파일 경로")
    a.add_argument("--prompt", default="", help="Suno 프롬프트/스타일 태그")
    a.add_argument("--mood", default="", help="분위기")
    a.add_argument("--bpm", type=int, default=None, help="BPM")
    a.add_argument("--date", default="", help="제작일 YYYY-MM-DD (기본: 오늘)")
    a.add_argument("--link", default="", help="곡 링크 (Suno URL 등)")
    a.add_argument("--artist", default="루루 크루", help="아티스트명 (기본: 루루 크루)")
    a.add_argument("--notes", default="", help="비고")
    a.add_argument("--allow-duplicate", action="store_true",
                   help="동일 제목·제작일 곡이 있어도 등록 허용 (기본: 중복 거부)")
    a.add_argument("--json", action="store_true", help="등록 결과를 JSON으로 출력")

    l = sub.add_parser("list", help="곡 목록 조회")
    l.add_argument("--genre", default=None, help="장르 필터")
    l.add_argument("--limit", type=int, default=None, help="최대 개수")
    l.add_argument("--json", action="store_true")

    s = sub.add_parser("show", help="곡 상세 조회")
    s.add_argument("id", type=int)
    s.add_argument("--json", action="store_true")

    se = sub.add_parser("search", help="키워드 검색")
    se.add_argument("keyword")
    se.add_argument("--json", action="store_true")

    d = sub.add_parser("delete", help="곡 삭제")
    d.add_argument("id", type=int)
    d.add_argument("--yes", action="store_true", help="확인 없이 삭제")

    sn = sub.add_parser("sns", help="SNS 소개 문구 생성")
    sn.add_argument("id", type=int)
    sn.add_argument("--platform", choices=["instagram", "youtube", "twitter", "tiktok", "all"], default="all")

    rk = sub.add_parser("release-kit", help="릴리즈 킷 생성")
    rk.add_argument("id", type=int)
    rk.add_argument("--out", default=None, help="저장할 파일/폴더 경로")

    sub.add_parser("stats", help="아카이브 통계")

    args = p.parse_args(argv)
    try:
        conn = connect(Path(args.db))
    except sqlite3.Error as e:
        print(f"오류: DB를 열 수 없습니다 ({args.db}): {e}", file=sys.stderr)
        return 2
    try:
        dispatch = {"add": cmd_add, "list": cmd_list, "show": cmd_show, "search": cmd_search,
                    "delete": cmd_delete, "sns": cmd_sns, "release-kit": cmd_release_kit, "stats": cmd_stats}
        return dispatch[args.cmd](conn, args)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
