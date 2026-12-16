import unittest

import core


class TestCore(unittest.TestCase):
    def test_add(self):
        self.assertEqual(core.add(1, 2), 3)

    def test_ignite(self):
        self.assertEqual(core.Engine().ignite(3), 6)


if __name__ == "__main__":
    unittest.main()
