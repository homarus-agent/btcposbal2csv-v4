"""End-to-end tests against a small synthetic chainstate LevelDB."""

import csv
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import plyvel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import utils

from tests.helpers import H160, WPKH_SCRIPT, TR_SCRIPT, b128_encode, coin

ROOT = Path(__file__).resolve().parents[1]
GENESIS_TIME = 1231006505
OBFUSCATION_KEY = b'\x01\x02\x03\x04\x05\x06\x07\x08'


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        datadir = Path(self.tmp.name)
        self.chainstate = datadir / 'chainstate'
        self.blocks = datadir / 'blocks' / 'index'
        self.chainstate.mkdir()
        self.blocks.mkdir(parents=True)

        self.txids = {
            'p2pkh': bytes(range(32)),
            'p2wpkh': bytes(range(32, 64)),
            'p2tr': bytes(range(64, 96)),
            'zero': bytes(range(96, 128)),
        }
        self.coins = {
            'p2pkh': coin(200, 9, 0, H160),               # height 100, 1e8 sat
            'p2wpkh': coin(203, 10, 6 + len(WPKH_SCRIPT), WPKH_SCRIPT),  # height 101
            'p2tr': coin(204, 11, 6 + len(TR_SCRIPT), TR_SCRIPT),        # height 102
            'zero': coin(206, 0, 0, H160),                # skipped by iter_utxos
        }
        self.ntimes = {0: GENESIS_TIME}
        for height in (100, 101, 102, 103):
            self.ntimes[height] = GENESIS_TIME + height * 600

        with plyvel.DB(str(self.chainstate), create_if_missing=True, compression=None) as db:
            db.put(b'\x0e\x00obfuscate_key', bytes([len(OBFUSCATION_KEY)]) + OBFUSCATION_KEY)
            for name, coin_bytes in self.coins.items():
                key = b'C' + self.txids[name] + b128_encode(0)
                db.put(key, utils.deobfuscate_bytes(OBFUSCATION_KEY, coin_bytes))

        with plyvel.DB(str(self.blocks), create_if_missing=True, compression=None) as db:
            for height, ntime in self.ntimes.items():
                header = ((1).to_bytes(4, 'little') + bytes(32) + bytes(32) +
                          ntime.to_bytes(4, 'little') + bytes(4) + bytes(4))
                record = b128_encode(80100) + b128_encode(height) + header
                db.put(b'b' + height.to_bytes(32, 'little'), record)

        self.dates = utils.load_block_dates(str(self.blocks))
        self.expected_date = lambda h: datetime.fromtimestamp(
            self.ntimes[h], timezone.utc).strftime('%Y-%m-%d')

    def test_load_block_dates(self):
        self.assertEqual(self.dates[0], self.expected_date(0))
        self.assertEqual(self.dates[100], self.expected_date(100))
        self.assertEqual(self.dates[102], self.expected_date(102))

    def test_parse_ldb(self):
        rows = {row[3]: row for row in utils.parse_ldb(
            str(self.chainstate), types={0, 'p2wpkh', 'p2tr'},
            block_dates=self.dates)}
        self.assertEqual(set(rows), {txid[::-1].hex() for txid in self.txids.values()})
        self.assertEqual(rows[self.txids['p2pkh'][::-1].hex()],
                         (100, self.expected_date(100),
                          utils.hash_160_to_btc_address(H160, 0),
                          self.txids['p2pkh'][::-1].hex(), 100_000_000, 'p2pkh'))
        self.assertEqual(rows[self.txids['p2tr'][::-1].hex()][5], 'p2tr')

    def test_cli_streaming_and_sorting(self):
        out = Path(self.tmp.name) / 'out.csv'
        base = [sys.executable, str(ROOT / 'btcposbal2csv.py'),
                str(self.chainstate), str(out), '--blocks_index', str(self.blocks)]
        result = subprocess.run(base, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        with out.open(newline='') as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames,
                             ['height', 'date', 'address', 'txid', 'value_satoshi', 'type'])
            rows = list(reader)
        self.assertEqual(len(rows), 3)  # zero-value output skipped
        self.assertEqual({r['type'] for r in rows}, {'p2pkh', 'p2wpkh', 'p2tr'})
        self.assertEqual(rows[0]['date'], self.expected_date(100))

        result = subprocess.run(base + ['--sort', 'DESC'], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        with out.open(newline='') as f:
            amounts = [int(r['value_satoshi']) for r in csv.DictReader(f)]
        self.assertEqual(amounts, [1_000_000_000, 100_000_000, 2])

        result = subprocess.run(base + ['--sort', 'ASC', '--lowmem'], cwd=ROOT,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        with out.open(newline='') as f:
            amounts = [int(r['value_satoshi']) for r in csv.DictReader(f)]
        self.assertEqual(amounts, [2, 100_000_000, 1_000_000_000])

    def test_missing_chainstate_does_not_create_database(self):
        missing = Path(self.tmp.name) / 'does-not-exist'
        out = Path(self.tmp.name) / 'out.csv'
        result = subprocess.run(
            [sys.executable, str(ROOT / 'btcposbal2csv.py'), str(missing), str(out)],
            cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(missing.exists())

    def test_convert2ripemd160(self):
        csvfile = Path(self.tmp.name) / 'addresses.csv'
        with csvfile.open('w', newline='') as f:
            writer = csv.writer(f, lineterminator='\n')
            writer.writerow(('height', 'date', 'address', 'txid', 'value_satoshi', 'type'))
            writer.writerow((100, '2009-01-13', utils.hash_160_to_btc_address(H160, 0),
                             'aa', 1, 'p2pkh'))
            writer.writerow((101, '2009-01-13', utils.witness_script_to_address(WPKH_SCRIPT.hex())[1],
                             'bb', 2, 'p2wpkh'))
            writer.writerow((102, '2009-01-13', 'not-an-address', 'cc', 3, 'p2pkh'))
        result = subprocess.run(
            [sys.executable, str(ROOT / 'convert2ripemd160.py'), str(csvfile)],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(csv.reader(result.stdout.splitlines()))
        self.assertEqual(rows[0][-1], 'ripemd')
        self.assertEqual(len(rows), 3)  # malformed row skipped
        self.assertEqual(rows[1][-1], H160.hex())
        self.assertEqual(rows[2][-1], H160.hex())


if __name__ == '__main__':
    unittest.main()
