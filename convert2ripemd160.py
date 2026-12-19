import base58
import binascii
import argparse
import bech32


def tocondensed(add_or_pk):
    return base58.b58decode(add_or_pk)[1:-4]


def process(csvfile):
    with open(csvfile, 'r') as f:
        header = f.readline().rstrip('\n')
        columns = header.split(',')
        # Old files had the address in column 0; new files have it in column 2.
        address_column = columns.index('address') if 'address' in columns else 0
        print(header + ',ripemd')

        for row in f:
            if row.strip() == '':
                break
            line = row.rstrip('\n')
            address = line.split(',')[address_column]

            if address[:3].lower() == 'bc1':
                _, script_int = bech32.decode('bc', address.lower())
                ripemd_encoded = binascii.hexlify(bytearray(script_int))
            else:
                ripemd_bin = tocondensed(address)
                ripemd_encoded = binascii.hexlify(ripemd_bin)
            print(line + ',' + ripemd_encoded.decode())


def input_args():
    parser = argparse.ArgumentParser(description='Read csv file with btc address as first column'\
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