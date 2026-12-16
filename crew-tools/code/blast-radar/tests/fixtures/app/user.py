"""메서드 호출 모듈."""
from core import Engine


def go():
    e = Engine()
    return e.ignite(3)
