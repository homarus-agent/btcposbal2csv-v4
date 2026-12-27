"""Argument parsing tests."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import btcposbal2csv


class TestArgs(unittest.TestCase):
    def test_str2bool(self):
        for value in ('1', 'true', 'YES', ' y ', 't'):
            self.assertTrue(btcposbal2csv.str2bool(value))
        for value in ('0', 'false', 'no', 'n', 'random'):
            self.assertFalse(btcposbal2csv.str2bool(value))
        self.assertTrue(btcposbal2csv.str2bool(True))
        self.assertFalse(btcposbal2csv.str2bool(False))

    def test_defaults(self):
        with patch.object(sys, 'argv', ['prog', 'chainstate', 'out.csv']):
            args = btcposbal2csv.input_args()
        self.assertEqual(args.network, 'main')
        self.assertEqual(args.bitcoin_version, 0.15)
        self.assertIsNone(args.sort)
        self.assertFalse(args.lowmem)
        self.assertTrue(btcposbal2csv.get_types(args) >= {0, 1, 'p2wpkh', 'p2wsh', 'p2tr'})

    def test_bad_sort(self):
        with patch.object(sys, 'argv', ['prog', 'chainstate', 'out.csv', '--sort', 'up']):
            with self.assertRaises(SystemExit):
                btcposbal2csv.input_args()

    def test_keep_sqlite_requires_lowmem(self):
        with patch.object(sys, 'argv', ['prog', 'chainstate', 'out.csv',
                                        '--keep_sqlite', 'db.sqlite']):
            with self.assertRaises(SystemExit):
                btcposbal2csv.input_args()

    def test_network_choice(self):
        with patch.object(sys, 'argv', ['prog', 'chainstate', 'out.csv', '--network', 'test']):
            self.assertEqual(btcposbal2csv.input_args().network, 'test')
        with patch.object(sys, 'argv', ['prog', 'chainstate', 'out.csv', '--network', 'bogus']):
            with self.assertRaises(SystemExit):
                btcposbal2csv.input_args()


if __name__ == '__main__':
    unittest.main()
