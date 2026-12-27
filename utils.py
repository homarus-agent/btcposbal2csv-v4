from hashlib import sha256, new
from datetime import datetime, timezone
import os
import plyvel
from binascii import hexlify, unhexlify, Error as BinasciiError
from base58 import b58encode
import bech32
import sys
from contextlib import closing

# THIS functions are from bitcoin_tools and was only mildly changed.
# Please refer to readme.md for the proper link to that library.

# Fee per byte range
NSPECIALSCRIPTS = 6

# Progress is written to stderr so stdout stays usable for piping CSV output.
PROGRESS_INTERVAL = 100_000


def progress(message):
    sys.stderr.write('\r%s' % message)
    sys.stderr.flush()

# Network parameters: base58 version bytes for P2PKH/P2SH and the bech32 HRP.
NETWORKS = {
    'main': {'p2pkh': 0, 'p2sh': 5, 'hrp': 'bc'},
    'test': {'p2pkh': 111, 'p2sh': 196, 'hrp': 'tb'},
    'regtest': {'p2pkh': 111, 'p2sh': 196, 'hrp': 'bcrt'},
}


def _hex_to_bytes(value):
    """Accept a hex str or bytes holding ASCII hex; return raw bytes."""
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value)
    try:
        return unhexlify(value)
    except (BinasciiError, TypeError) as exc:
        raise ValueError('invalid hex input') from exc


def _coerce_hex_or_raw(value, raw_lengths):
    """Accept raw bytes of a known length, or a hex str/ASCII-hex bytes."""
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        if len(raw) in raw_lengths:
            return raw
    return _hex_to_bytes(value)


def _script_size(out_type):
    if out_type in (0, 1):
        return 20
    if out_type in (2, 3, 4, 5):
        return 33
    return out_type - NSPECIALSCRIPTS


def txout_decompress(x):
    """ Decompresses the Satoshi amount of a UTXO stored in the LevelDB. Code is a port from the Bitcoin Core C++
    source:
        https://github.com/bitcoin/bitcoin/blob/v0.13.2/src/compressor.cpp#L161#L185

    :param x: Compressed amount to be decompressed.
    :type x: int
    :return: The decompressed amount of satoshi.
    :rtype: int
    """

    if x == 0:
        return 0
    x -= 1
    e = x % 10
    x //= 10
    if e < 9:
        d = (x % 9) + 1
        x //= 9
        n = x * 10 + d
    else:
        n = x + 1
    while e > 0:
        n *= 10
        e -= 1
    return n


def b128_decode(data):
    """ Performs the MSB base-128 decoding of a given value. Used to decode variable integers (varints) from the LevelDB.
    The code is a port from the Bitcoin Core C++ source. Notice that the code is not exactly the same since the original
    one reads directly from the LevelDB.

    The decoding is used to decode Satoshi amounts stored in the Bitcoin LevelDB (chainstate). After decoding, values
    are decompressed using txout_decompress.

    The decoding can be also used to decode block height values stored in the LevelDB. In his case, values are not
    compressed.

    Original code can be found in:
        https://github.com/bitcoin/bitcoin/blob/v0.13.2/src/serialize.h#L360#L372

    Examples and further explanation can be found in b128_encode function.

    :param data: The base-128 encoded value to be decoded.
    :type data: hex str
    :return: The decoded value
    :rtype: int
    """

    n = 0
    i = 0
    while True:
        d = int(data[2 * i:2 * i + 2], 16)
        n = n << 7 | d & 0x7F
        if d & 0x80:
            n += 1
            i += 1
        else:
            return n


def parse_b128(utxo, offset=0):
    """ Parses a given serialized UTXO to extract a base-128 varint.

    :param utxo: Serialized UTXO from which the varint will be parsed.
    :type utxo: hex str
    :param offset: Offset where the beginning of the varint if located in the UTXO.
    :type offset: int
    :return: The extracted varint, and the offset of the byte located right after it.
    :rtype: hex str, int
    """

    data = utxo[offset:offset+2]
    offset += 2
    more_bytes = int(data, 16) & 0x80  # MSB b128 Varints have set the bit 128 for every byte but the last one,
    # indicating that there is an additional byte following the one being analyzed. If bit 128 of the byte being read is
    # not set, we are analyzing the last byte, otherwise, we should continue reading.
    while more_bytes:
        data += utxo[offset:offset+2]
        more_bytes = int(utxo[offset:offset+2], 16) & 0x80
        offset += 2

    return data, offset


def decode_utxo(coin, outpoint, version=0.15):
    """
    Decodes a LevelDB serialized UTXO for Bitcoin core v 0.15 onwards. The serialized format is defined in the Bitcoin
    Core source code as outpoint:coin.

    Outpoint structure is as follows: key | tx_hash | index.

    Where the key corresponds to b'C', or 43 in hex. The transaction hash in encoded in Little endian, and the index
    is a base128 varint. The corresponding Bitcoin Core source code can be found at:

    https://github.com/bitcoin/bitcoin/blob/ea729d55b4dbd17a53ced474a8457d4759cfb5a5/src/txdb.cpp#L40-L53

    On the other hand, a coin if formed by: code | value | out_type | script.

    Where code encodes the block height and whether the tx is coinbase or not, as 2*height + coinbase, the value is
    a txout_compressed base128 Varint, the out_type is also a base128 Varint, and the script is the remaining data.
    The corresponding Bitcoin Core soruce code can be found at:

    https://github.com/bitcoin/bitcoin/blob/6c4fecfaf7beefad0d1c3f8520bf50bb515a0716/src/coins.h#L58-L64

    :param coin: The coin to be decoded (extracted from the chainstate)
    :type coin: str
    :param outpoint: The outpoint to be decoded (extracted from the chainstate)
    :type outpoint: str
    :param version: Bitcoin Core version that created the chainstate LevelDB
    :return; The decoded UTXO.
    :rtype: dict
    """

    decoded = decode_utxo_bytes(_hex_to_bytes(coin), _hex_to_bytes(outpoint), version)
    # Keep the historical return shape: data fields are ASCII-hex bytes.
    return {
        'tx_id': hexlify(decoded['tx_id']),
        'index': decoded['index'],
        'coinbase': decoded['coinbase'],
        'outs': [dict(out, data=hexlify(out['data'])) for out in decoded['outs']],
        'height': decoded['height'],
    }


def decode_utxo_v08_v014(utxo):
    """ Disclaimer: The internal structure of the chainstate LevelDB has been changed with Bitcoin Core v 0.15 release.
    Therefore, this function works for chainstate created with Bitcoin Core v 0.08-v0.14, for v 0.15 onwards use
    decode_utxo.

    Decodes a LevelDB serialized UTXO for Bitcoin core v 0.08 - v 0.14. The serialized format is defined in the Bitcoin
    Core source as follows:

     Serialized format:
     - VARINT(nVersion)
     - VARINT(nCode)
     - unspentness bitvector, for vout[2] and further; least significant byte first
     - the non-spent CTxOuts (via CTxOutCompressor)
     - VARINT(nHeight)

     The nCode value consists of:
     - bit 1: IsCoinBase()
     - bit 2: vout[0] is not spent
     - bit 4: vout[1] is not spent
     - The higher bits encode N, the number of non-zero bytes in the following bitvector.
        - In case both bit 2 and bit 4 are unset, they encode N-1, as there must be at
        least one non-spent output).

    VARINT refers to the CVarint used along the Bitcoin Core client, that is base128 encoding. A CTxOut contains the
    compressed amount of satoshi that the UTXO holds. That amount is encoded using the equivalent to txout_compress +
    b128_encode.

    :param utxo: UTXO to be decoded (extracted from the chainstate)
    :type utxo: hex str
    :return; The decoded UTXO.
    :rtype: dict
    """

    decoded = decode_utxo_v08_v014_bytes(_hex_to_bytes(utxo))
    return {
        'version': decoded['version'],
        'coinbase': decoded['coinbase'],
        'outs': [dict(out, data=hexlify(out['data'])) for out in decoded['outs']],
        'height': decoded['height'],
    }


def decode_utxo_bytes(coin, outpoint, version=0.15):
    """Bytes-first counterpart of decode_utxo(), without hex-string round trips.

    'tx_id' and each output's 'data' are raw bytes in the returned dict.
    """
    if 0.08 <= version < 0.15:
        return decode_utxo_v08_v014_bytes(coin)
    if version < 0.08:
        raise ValueError('The UTXO decoder only works for version 0.08 onwards.')
    if not outpoint or outpoint[0:1] != b'C':
        raise ValueError('not a UTXO outpoint (expected prefix 0x43)')
    if len(outpoint) < 34:
        raise ValueError('short UTXO outpoint')

    tx_id = outpoint[1:33]
    tx_index, _ = b128_decode_bytes(outpoint, 33)

    code, offset = b128_decode_bytes(coin, 0)
    height, coinbase = code >> 1, code & 0x01
    compressed_amount, offset = b128_decode_bytes(coin, offset)
    amount = txout_decompress(compressed_amount)
    out_type, offset = b128_decode_bytes(coin, offset)

    data_size = _script_size(out_type)
    if out_type in (2, 3, 4, 5):
        offset -= 1  # the pubkey prefix byte is part of the script data
    script = coin[offset:offset + data_size]
    if len(script) != data_size:
        raise ValueError('truncated UTXO script (out_type %d)' % out_type)

    return {
        'tx_id': tx_id,
        'index': tx_index,
        'coinbase': coinbase,
        'outs': [{'amount': amount, 'out_type': out_type, 'data': script}],
        'height': height,
    }


def decode_utxo_v08_v014_bytes(utxo):
    """Bytes-first counterpart of decode_utxo_v08_v014()."""
    version, offset = b128_decode_bytes(utxo, 0)
    code, offset = b128_decode_bytes(utxo, offset)
    coinbase = code & 0x01

    vout = [(code | 0x01) & 0x02, (code | 0x01) & 0x04]
    if not vout[0] and not vout[1]:
        n = (code >> 3) + 1
        vout = []
    else:
        n = code >> 3
        vout = [i for i in range(len(vout)) if vout[i] != 0]

    if n > 0:
        bitvector = bytearray()
        while n:
            if offset >= len(utxo):
                raise ValueError('truncated unspentness bitvector')
            byte = utxo[offset]
            if byte != 0:
                n -= 1
            bitvector.append(byte)
            offset += 1
        # LSB-first bit order identifies output indexes i + 2.
        bin_data = format(int.from_bytes(bitvector, 'little'), '0%db' % (n * 8))[::-1]
        vout += [i + 2 for i, bit in enumerate(bin_data) if bit == '1']

    outs = []
    for i in vout:
        compressed_amount, offset = b128_decode_bytes(utxo, offset)
        amount = txout_decompress(compressed_amount)
        out_type, offset = b128_decode_bytes(utxo, offset)
        data_size = _script_size(out_type)
        if out_type in (2, 3, 4, 5):
            offset -= 1
        data = utxo[offset:offset + data_size]
        if len(data) != data_size:
            raise ValueError('truncated UTXO script (out_type %d)' % out_type)
        offset += data_size
        outs.append({'index': i, 'amount': amount, 'out_type': out_type, 'data': data})

    height, offset = b128_decode_bytes(utxo, offset)
    if offset != len(utxo):
        raise ValueError('trailing bytes in serialized UTXO')
    return {'version': version, 'coinbase': coinbase, 'outs': outs, 'height': height}


def parse_ldb(fin_name, version=0.15, types=(0, 1), block_dates=None, network='main'):
    """Yield one row per unspent output from a chainstate LevelDB.

    Rows are (height, date, address, txid, value_satoshi, script_type).  types
    may contain legacy out_type codes (ints) and/or witness labels (strings).
    """
    if network not in NETWORKS:
        raise ValueError('unknown network %r' % network)
    params = NETWORKS[network]
    counter = 0
    not_decoded = [0, 0]
    if 0.08 <= version < 0.15:
        prefix = b'c'
    elif version < 0.08:
        raise ValueError('The UTXO decoder only works for version 0.08 onwards.')
    else:
        prefix = b'C'

    # plyvel creates LOCK/LOG even with create_if_missing=False, so check for a
    # real LevelDB rather than accidentally creating an empty one.
    if not os.path.isdir(fin_name) or not os.path.exists(os.path.join(fin_name, 'CURRENT')):
        raise ValueError('not a chainstate LevelDB: %s' % fin_name)

    with closing(plyvel.DB(fin_name, compression=None, create_if_missing=False)) as db:
        key_record = db.get(unhexlify('0e00') + b'obfuscate_key')
        o_key = key_record[1:] if key_record else b''  # first byte is the key length

        for key, o_value in db.iterator(prefix=prefix):
            value = deobfuscate_bytes(o_key, o_value)
            decoded = decode_utxo_bytes(value, key, version)
            txid = decoded['tx_id'][::-1].hex()
            height = decoded['height']
            date = block_dates.get(height, '') if block_dates else ''

            for out in decoded['outs']:
                counter += 1
                if counter % PROGRESS_INTERVAL == 0:
                    progress('parsed transactions: %d' % counter)

                out_type = out['out_type']
                amount = out['amount']
                if out_type == 0:
                    if out_type not in types:
                        continue
                    add = hash_160_to_btc_address(out['data'], params['p2pkh'])
                    yield height, date, add, txid, amount, 'p2pkh'
                elif out_type == 1:
                    if out_type not in types:
                        continue
                    add = hash_160_to_btc_address(out['data'], params['p2sh'])
                    yield height, date, add, txid, amount, 'p2sh'
                elif out_type in (2, 3, 4, 5):
                    if out_type not in types:
                        continue
                    add = pubkey_to_btc_address(out['data'], params['p2pkh'])
                    yield height, date, add, txid, amount, 'p2pk'
                else:
                    # Non-special scripts are witness programs (P2WPKH, P2WSH,
                    # P2TR and other witness versions).
                    label, add = _witness_address_from_raw(out['data'], params['hrp'])
                    if label is not None and (label in types or
                                              (label.startswith('witness_v') and 'other_witness' in types)):
                        yield height, date, add, txid, amount, label
                    else:
                        not_decoded[0] += 1
                        not_decoded[1] += amount

        print('\nunable to decode %d transactions' % not_decoded[0], file=sys.stderr)
        print('totaling %d satoshi' % not_decoded[1], file=sys.stderr)


def deobfuscate_value(obfuscation_key, value):
    """
    De-obfuscate a given value parsed from the chainstate.

    :param obfuscation_key: Key used to obfuscate the given value (extracted from the chainstate).
    :type obfuscation_key: str
    :param value: Obfuscated value.
    :type value: str
    :return: The de-obfuscated value.
    :rtype: str.
    """

    return deobfuscate_bytes(_hex_to_bytes(obfuscation_key),
                             _hex_to_bytes(value)).hex()


def change_endianness(x):
    """ Changes the endianness (from BE to LE and vice versa) of a given value.

    :param x: Given value which endianness will be changed.
    :type x: hex str
    :return: The opposite endianness representation of the given value.
    :rtype: hex str
    """

    # bytes/str are both accepted; the hex string is the working representation.
    if isinstance(x, bytes):
        x = x.decode('ascii')
    # If there is an odd number of elements, we make it even by adding a 0
    if (len(x) % 2) == 1:
        x += "0"
    return hexlify(unhexlify(x)[::-1]).decode('ascii')


def b128_decode_bytes(data, offset=0):
    """Decode a Bitcoin Core VARINT straight from bytes.

    Same scheme as b128_decode() but avoids the hex-string round trip. Returns
    the decoded value and the offset of the first byte after the varint.
    """
    n = 0
    while True:
        if offset >= len(data):
            raise ValueError('truncated base-128 varint')
        d = data[offset]
        offset += 1
        n = (n << 7) | (d & 0x7F)
        if d & 0x80:
            # Bitcoin Core subtracts one from every non-final digit.
            n += 1
        else:
            return n, offset


def deobfuscate_bytes(obfuscation_key, value):
    """XOR a LevelDB value with the (repeated) obfuscation key."""
    if not obfuscation_key:
        return value
    extended = (obfuscation_key * (len(value) // len(obfuscation_key) + 1))[:len(value)]
    return (int.from_bytes(value, 'big') ^ int.from_bytes(extended, 'big')).to_bytes(len(value), 'big')


def load_block_dates(blocks_index=None, chainstate=None):
    """Build a {height: 'YYYY-MM-DD'} map from Bitcoin Core's block index.

    The block index lives in <datadir>/blocks/index and stores a CDiskBlockIndex
    value under each 'b' key. Its tail is the block header (nVersion, hashPrev,
    hashMerkleRoot, nTime, nBits, nNonce), so nTime sits 8..12 bytes from the end
    regardless of the Bitcoin Core version. nHeight is the second varint in the
    record (the first one is the serialization/stream version).
    """
    if blocks_index is None:
        if chainstate is None:
            return {}
        # chainstate lives at <datadir>/chainstate; the index is its sibling.
        blocks_index = os.path.join(
            os.path.dirname(os.path.abspath(chainstate)), 'blocks', 'index')
    if (not os.path.isdir(blocks_index) or
            not os.path.exists(os.path.join(blocks_index, 'CURRENT'))):
        return {}

    try:
        db = plyvel.DB(blocks_index, compression=None, create_if_missing=False)
    except plyvel.Error as exc:
        print('could not open block index %s: %s' % (blocks_index, exc), file=sys.stderr)
        return {}

    with closing(db):
        # The obfuscation key is stored as a serialized string: length byte + key.
        o_key = db.get(unhexlify('0e00') + b'obfuscate_key')
        if o_key is not None:
            o_key = o_key[1:]

        def scan(skip_version):
            dates = {}
            for _key, o_value in db.iterator(prefix=b'b'):
                value = deobfuscate_bytes(o_key, o_value)
                if len(value) < 80:
                    continue
                try:
                    if skip_version:
                        _stream_version, offset = b128_decode_bytes(value, 0)
                        height, _ = b128_decode_bytes(value, offset)
                    else:
                        height, _ = b128_decode_bytes(value, 0)
                    ntime = int.from_bytes(value[-12:-8], 'little')
                except (IndexError, ValueError):
                    continue
                # 1231006505 is the genesis block timestamp; ignore junk records.
                if ntime < 1231006505:
                    continue
                dates[height] = datetime.fromtimestamp(ntime, timezone.utc).strftime('%Y-%m-%d')
            return dates

        # Older chainstates may not include the stream-version varint. Genesis
        # is always at height 0, so its presence tells us which layout we read.
        dates = scan(True)
        if 0 not in dates:
            dates = scan(False)
    return dates


def pubkey_to_btc_address(pubkey, v=0):
    """Turn a compacted P2PK public key from the chainstate into an address.

    The chainstate stores 33 bytes: a leading byte (0x02-0x05) plus the 32-byte
    x coordinate. Types 4/5 are the compressed form of an uncompressed key, so
    the full 65-byte key has to be recovered before hashing. Accepts raw bytes
    or a hex str / bytes holding hex digits.
    """
    raw = _coerce_hex_or_raw(pubkey, (33, 65))
    if len(raw) == 65:
        full_pubkey = raw
    else:
        prefix, x = raw[0], raw[1:]
        if prefix in (2, 3):
            full_pubkey = raw
        elif prefix in (4, 5):
            p = 2 ** 256 - 2 ** 32 - 977
            xi = int.from_bytes(x, 'big')
            alpha = (pow(xi, 3, p) + 7) % p
            beta = pow(alpha, (p + 1) // 4, p)
            if (beta * beta) % p != alpha:
                raise ValueError('invalid public key: %s' % raw.hex())
            if beta % 2 != prefix - 4:
                beta = p - beta
            full_pubkey = b'\x04' + x + beta.to_bytes(32, 'big')
        else:
            raise ValueError('unknown public key type: %s' % raw.hex())

    h160 = new('ripemd160', sha256(full_pubkey).digest()).digest()
    return hash_160_to_btc_address(h160, v)


def witness_script_to_address(script, hrp='bc'):
    """Classify a witness scriptPubKey given as hex and return (label, address).

    Returns (None, None) when the script is not a standard witness program.
    """
    return _witness_address_from_raw(_hex_to_bytes(script), hrp)


def _witness_address_from_raw(raw, hrp='bc'):
    """Bytes-first counterpart of witness_script_to_address()."""
    if len(raw) < 4:
        return None, None

    version_op, push = raw[0], raw[1]
    program = raw[2:]
    if push != len(program) or not 2 <= len(program) <= 40:
        return None, None

    if version_op == 0x00:  # OP_0
        if len(program) == 20:
            label = 'p2wpkh'
        elif len(program) == 32:
            label = 'p2wsh'
        else:
            return None, None
        witver = 0
    elif 0x51 <= version_op <= 0x60:  # OP_1 .. OP_16
        witver = version_op - 0x50
        label = 'p2tr' if witver == 1 and len(program) == 32 else 'witness_v%d' % witver
    else:
        return None, None

    address = bech32.encode(hrp, witver, program)
    if address is None:
        return None, None
    return label, address


def hash_160_to_btc_address(h160, v):
    """Calculate the Base58Check address for a 20-byte hash160.

    ``h160`` may be raw bytes or a hex str; ``v`` is the network version byte
    (0/111 for P2PKH on mainnet/testnet, 5/196 for P2SH).
    """
    raw = _coerce_hex_or_raw(h160, (20,))
    if len(raw) != 20:
        raise ValueError('hash160 must be 20 bytes, got %d' % len(raw))

    vh160 = bytes([v]) + raw
    h = sha256(sha256(vh160).digest()).digest()
    return b58encode(vh160 + h[:4]).decode('ascii')
