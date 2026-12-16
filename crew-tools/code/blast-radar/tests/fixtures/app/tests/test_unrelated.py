import unittest


class TestUnrelated(unittest.TestCase):
    def test_arith(self):
        self.assertEqual(1 + 1, 2)


if __name__ == "__main__":
    unittest.main()
