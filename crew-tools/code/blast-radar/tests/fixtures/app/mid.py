"""중간 모듈: 별칭 import로 core.add 호출."""
from core import add as plus


def compute(x):
    return plus(x, 1)
