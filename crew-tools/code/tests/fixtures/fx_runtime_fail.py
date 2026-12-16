"""실행 실패 픽스처."""
import sys
print("실패", file=sys.stderr)
sys.exit(3)
