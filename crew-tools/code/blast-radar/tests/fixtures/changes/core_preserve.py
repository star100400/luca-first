"""핵심 연산 모듈."""


def add(a, b):
    """두 수를 더한다 (동작 보존 리팩터링)."""
    result = a + b
    return result


def mul(a, b):
    return a * b


class Engine:
    def ignite(self, x):
        return x * 2
