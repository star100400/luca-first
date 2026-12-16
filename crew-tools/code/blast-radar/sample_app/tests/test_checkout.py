import unittest

from checkout import checkout


class TestCheckout(unittest.TestCase):
    def test_checkout(self):
        r = checkout([500, 500], 0.2)
        self.assertEqual(r["amount"], 800)
        self.assertEqual(r["count"], 2)


if __name__ == "__main__":
    unittest.main()
