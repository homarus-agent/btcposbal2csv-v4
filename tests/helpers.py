"""Shared helpers for the test suite."""

# Synthetic test data. These values are not real Bitcoin keys or addresses.
H160 = bytes(range(20))
PUBKEY = b'\x02' + bytes(range(1, 33))
WPKH_SCRIPT = b'\x00\x14' + H160
WSH_SCRIPT = b'\x00\x20' + bytes(range(32, 64))
TR_SCRIPT = b'\x51\x20' + bytes(range(64, 96))


def b128_encode(n):
    """Encode a non-negative int as a Bitcoin Core base-128 varint.

    Non-final digits are stored one higher than their positional value, which
    is why the decoder adds one on every continuation byte.
    """
    if n < 0:
        raise ValueError(n)
    k, min_k = 0, 0
    while n > (128 * min_k + 127 if k else 127):
        k += 1
        min_k = (128 ** (k + 1) - 128) // 127
    m = n - min_k
    digits = []
    while m:
        digits.append(m % 128)
        m //= 128
    digits += [0] * (k + 1 - len(digits))
    return bytes([d | 0x80 for d in reversed(digits[1:])] + [digits[0]])


def coin(code, compressed_amount, out_type, data):
    return (b128_encode(code) + b128_encode(compressed_amount) +
            b128_encode(out_type) + data)
