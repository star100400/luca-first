import unittest

from pricing import total


class TestPricing(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total([100, 200, 300]), 600)

    def test_discount(self):
        self.assertEqual(total([1000], 0.1), 900)


if __name__ == "__main__":
    unittest.main()
