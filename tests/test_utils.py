"""Unit tests, including golden vectors captured from the pre-refactor code."""

import json
import sys
import unittest
from binascii import hexlify, unhexlify
from hashlib import new, sha256
from pathlib import Path

import base58
import bech32

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import utils

from tests.helpers import H160, PUBKEY, WPKH_SCRIPT, WSH_SCRIPT, TR_SCRIPT

VECTORS = json.loads((Path(__file__).parent / 'vectors.json').read_text())


def unmarker(obj):
    """Restore bytes that were serialized as {'__hex__': ...} in vectors.json."""
    if isinstance(obj, dict):
        if set(obj) == {'__hex__'}:
            return bytes.fromhex(obj['__hex__'])
        return {key: unmarker(value) for key, value in obj.items()}
    if isinstance(obj, list):
        return [unmarker(value) for value in obj]
    return obj


class TestVarintsAndAmounts(unittest.TestCase):
    def test_b128_decode(self):
        for vector in VECTORS['varints']:
            raw = bytes.fromhex(vector['hex'])
            with self.subTest(hex=vector['hex']):
                self.assertEqual(utils.b128_decode(vector['hex']), vector['value'])
                self.assertEqual(utils.b128_decode_bytes(raw),
                                 (vector['value'], len(raw)))

    def test_txout_decompress(self):
        for vector in VECTORS['decompress']:
            with self.subTest(compressed=vector['compressed']):
                self.assertEqual(utils.txout_decompress(vector['compressed']),
                                 vector['amount'])

    def test_truncated_varint_raises(self):
        with self.assertRaises(ValueError):
            utils.b128_decode_bytes(b'\x80')


class TestDecoding(unittest.TestCase):
    def setUp(self):
        self.outpoint = bytes.fromhex(VECTORS['outpoint_hex'])

    def test_legacy_decoder_v015(self):
        expected = {name: unmarker(row) for name, row in VECTORS['decode_v015'].items()}
        for name, coin_hex in VECTORS['coins'].items():
            with self.subTest(name=name):
                got = utils.decode_utxo(hexlify(bytes.fromhex(coin_hex)),
                                        hexlify(self.outpoint), 0.15)
                self.assertEqual(got, expected[name])

    def test_bytes_first_decoder_v015(self):
        expected = {name: unmarker(row) for name, row in VECTORS['decode_v015'].items()}
        for name, coin_hex in VECTORS['coins'].items():
            with self.subTest(name=name):
                legacy = expected[name]
                got = utils.decode_utxo_bytes(bytes.fromhex(coin_hex), self.outpoint, 0.15)
                self.assertEqual(got['tx_id'], unhexlify(legacy['tx_id']))
                self.assertEqual(got['index'], legacy['index'])
                self.assertEqual(got['coinbase'], legacy['coinbase'])
                self.assertEqual(got['height'], legacy['height'])
                self.assertEqual(len(got['outs']), 1)
                out = got['outs'][0]
                want = legacy['outs'][0]
                self.assertEqual(out['amount'], want['amount'])
                self.assertEqual(out['out_type'], want['out_type'])
                self.assertEqual(out['data'], unhexlify(want['data']))

    def test_legacy_decoder_v08_v014(self):
        expected = unmarker(VECTORS['decode_v08'])
        got = utils.decode_utxo_v08_v014(hexlify(bytes.fromhex(VECTORS['v08_hex'])))
        self.assertEqual(got, expected)
        raw = utils.decode_utxo_v08_v014_bytes(bytes.fromhex(VECTORS['v08_hex']))
        self.assertEqual(raw['height'], expected['height'])
        self.assertEqual(raw['outs'][0]['amount'], expected['outs'][0]['amount'])
        self.assertEqual(raw['outs'][0]['data'], unhexlify(expected['outs'][0]['data']))

    def test_bad_outpoint_rejected(self):
        with self.assertRaises(ValueError):
            utils.decode_utxo_bytes(b'\x00', b'\x01' + b'\x00' * 32, 0.15)

    def test_deobfuscation(self):
        for vector in VECTORS['deobfuscate']:
            with self.subTest(value=vector['value']):
                self.assertEqual(utils.deobfuscate_value(vector['key'], vector['value']),
                                 vector['expected'])
                self.assertEqual(
                    utils.deobfuscate_bytes(unhexlify(vector['key']),
                                            unhexlify(vector['value'])).hex(),
                    vector['expected'])


class TestAddresses(unittest.TestCase):
    def assert_base58check(self, address, version, payload):
        raw = base58.b58decode(address)
        self.assertEqual(raw[0], version)
        self.assertEqual(raw[1:-4], payload)
        checksum = sha256(sha256(raw[:-4]).digest()).digest()[:4]
        self.assertEqual(raw[-4:], checksum)

    def test_address_encoding(self):
        p2pkh = utils.hash_160_to_btc_address(H160.hex(), 0)
        p2sh = utils.hash_160_to_btc_address(H160.hex(), 5)
        p2pk = utils.pubkey_to_btc_address(PUBKEY.hex())
        self.assert_base58check(p2pkh, 0, H160)
        self.assert_base58check(p2sh, 5, H160)
        pubkey_h160 = new('ripemd160', sha256(PUBKEY).digest()).digest()
        self.assert_base58check(p2pk, 0, pubkey_h160)

        for label, script, witver in (('p2wpkh', WPKH_SCRIPT, 0),
                                      ('p2wsh', WSH_SCRIPT, 0),
                                      ('p2tr', TR_SCRIPT, 1)):
            with self.subTest(type=label):
                got_label, address = utils.witness_script_to_address(script.hex())
                self.assertEqual(got_label, label)
                self.assertEqual(bech32.decode('bc', address),
                                 (witver, list(script[2:])))
        self.assertEqual(utils.witness_script_to_address('76a914' + H160.hex() + '88ac'),
                         (None, None))

    def test_raw_bytes_inputs(self):
        self.assertEqual(utils.hash_160_to_btc_address(H160, 0),
                         utils.hash_160_to_btc_address(H160.hex(), 0))
        self.assertEqual(utils.pubkey_to_btc_address(PUBKEY),
                         utils.pubkey_to_btc_address(PUBKEY.hex()))
        self.assertEqual(utils._witness_address_from_raw(WPKH_SCRIPT),
                         utils.witness_script_to_address(WPKH_SCRIPT.hex()))
        self.assertEqual(utils._witness_address_from_raw(TR_SCRIPT),
                         utils.witness_script_to_address(TR_SCRIPT.hex()))

    def test_uncompressed_pubkey_recovery(self):
        # Types 4/5 store only the x coordinate; the full key must be recovered.
        # Find a small valid curve point without embedding a real key.
        p = 2 ** 256 - 2 ** 32 - 977
        for xi in range(1, 100):
            alpha = (pow(xi, 3, p) + 7) % p
            beta = pow(alpha, (p + 1) // 4, p)
            if (beta * beta) % p == alpha:
                break
        else:
            self.fail('no valid test point found')
        x = xi.to_bytes(32, 'big')
        beta_bytes = beta.to_bytes(32, 'big')
        prefix = 4 if beta % 2 == 0 else 5
        compressed = bytes([prefix]) + x
        full_pubkey = b'\x04' + x + beta_bytes
        expected_h160 = new('ripemd160', sha256(full_pubkey).digest()).digest()
        self.assertEqual(utils.pubkey_to_btc_address(compressed),
                         utils.hash_160_to_btc_address(expected_h160, 0))

    def test_other_networks(self):
        self.assertTrue(utils.hash_160_to_btc_address(H160, 111).startswith(('m', 'n')))
        self.assertTrue(utils._witness_address_from_raw(WPKH_SCRIPT, 'tb')[1].startswith('tb1'))
        self.assertTrue(utils._witness_address_from_raw(WPKH_SCRIPT, 'bcrt')[1].startswith('bcrt1'))

    def test_invalid_hash160_length(self):
        with self.assertRaises(ValueError):
            utils.hash_160_to_btc_address(b'\x00' * 19, 0)


if __name__ == '__main__':
    unittest.main()
