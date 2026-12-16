"""핵심 연산 모듈."""


def add(a, b, extra=0):
    return a + b + extra


def mul(a, b):
    return a * b


class Engine:
    def ignite(self, x):
        return x * 2
