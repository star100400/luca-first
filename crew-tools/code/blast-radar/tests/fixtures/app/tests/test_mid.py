import unittest

from mid import compute


class TestMid(unittest.TestCase):
    def test_compute(self):
        self.assertEqual(compute(1), 2)


if __name__ == "__main__":
    unittest.main()
