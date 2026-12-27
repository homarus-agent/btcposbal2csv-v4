import base58
import binascii
import argparse
import csv
import sys
import bech32

HRPS = ('bc', 'tb', 'bcrt')


def tocondensed(add_or_pk):
    return base58.b58decode(add_or_pk)[1:-4]


def address_hash(address):
    """Return the hash160 (base58) or witness program (bech32) as a hex str."""
    low = address.lower()
    for hrp in HRPS:
        if low.startswith(hrp + '1'):
            _, program = bech32.decode(hrp, low)
            if program is None:
                raise ValueError('invalid bech32 address: %s' % address)
            return binascii.hexlify(bytes(program)).decode()
    return binascii.hexlify(tocondensed(address)).decode()


def process(csvfile):
    with open(csvfile, 'r', newline='', encoding='utf-8') as f:
        reader = csv.reader(f)
        try:
            header = next(reader)
        except StopIteration:
            return
        # Old files had the address in column 0; new files have it in column 2.
        address_column = header.index('address') if 'address' in header else 0

        writer = csv.writer(sys.stdout, lineterminator='\n')
        writer.writerow(header + ['ripemd'])
        for lineno, row in enumerate(reader, start=2):
            if not row:
                continue
            try:
                hashed = address_hash(row[address_column])
            except (ValueError, binascii.Error, IndexError) as exc:
                print('skipping line %d: %s' % (lineno, exc), file=sys.stderr)
                continue
            writer.writerow(row + [hashed])


def input_args():
    parser = argparse.ArgumentParser(description='Read csv file with btc address as first column'
                                                 ' encodes it to ripemd160 binascii representation and writes to stdout'
                                     )
    parser.add_argument(
        'csvin',
        metavar='csv file',
        type=str,
        help='path to csv file with btc address in first column (usually output of btcposbal2csv)'
    )

    a = parser.parse_args()
    return a


if __name__ == '__main__':
    args = input_args()
    process(args.csvin)
