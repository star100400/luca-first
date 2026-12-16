"""실행 시 실패하는 테스트 스크립트 (문법은 정상)."""
import sys

print("실행 중 오류 발생", file=sys.stderr)
sys.exit(3)
