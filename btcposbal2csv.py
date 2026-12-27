import os
import sys
import csv
import tempfile
import argparse
import sqlite3
from utils import parse_ldb, load_block_dates, progress, NETWORKS


def str2bool(value):
    if isinstance(value, bool):
        return value
    return value.strip().lower() in ('1', 'true', 'yes', 'y', 't')


def input_args():
    parser = argparse.ArgumentParser(description='Process UTXO set from chainstate and write one row per unspent'
                                                 ' output to csv')
    parser.add_argument(
        'chainstate',
        metavar='PATH_TO_CHAINSTATE_DIR',
        type=str,
        help='path to bitcoin chainstate directory (usually in full node data dir)'
    )
    parser.add_argument(
        '--bitcoin_version',
        type=float,
        default=0.15,
        help='versions of bitcoin node, acceptable values 0.08 - 0.15, default 0.15 should be OK'
    )
    parser.add_argument(
        'out',
        metavar='OUTFILE',
        type=str,
        default=None,
        help='output file in .csv'
    )
    parser.add_argument(
        '--keep_sqlite',
        metavar='PATH_TO_SQLITE_FILE)',
        type=str,
        default=None,
        help='output sqlite database file'
    )
    parser.add_argument(
        '--lowmem',
        action='store_true',
        help='use a temporary sqlite database instead of holding all rows in memory'
    )
    parser.add_argument(
        '--P2PKH',
        metavar='bool',
        type=str2bool,
        default=True,
        help='include P2PKH outputs, default 1'
    )
    parser.add_argument(
        '--P2SH',
        metavar='bool',
        type=str2bool,
        default=True,
        help='include P2SH outputs, default 1'
    )
    parser.add_argument(
        '--P2PK',
        metavar='bool',
        type=str2bool,
        default=False,
        help='include P2PK outputs, default 0 '
             'the address is derived from the public key hashed as if it were P2PKH'
    )
    parser.add_argument(
        '--P2WPKH',
        metavar='bool',
        type=str2bool,
        default=True,
        help='include native segwit v0 P2WPKH outputs (bech32), default 1'
    )
    parser.add_argument(
        '--P2WSH',
        metavar='bool',
        type=str2bool,
        default=True,
        help='include native segwit v0 P2WSH outputs (bech32), default 1'
    )
    parser.add_argument(
        '--P2TR',
        metavar='bool',
        type=str2bool,
        default=True,
        help='include taproot / segwit v1 outputs (bech32m), default 1'
    )
    parser.add_argument(
        '--other_witness',
        metavar='bool',
        type=str2bool,
        default=False,
        help='include witness versions 2-16 (bech32m), default 0'
    )
    parser.add_argument(
        '--sort',
        metavar='ASC/DESC',
        type=str,
        default=None,
        help='sort outputs by amount '
             'ASCending / DESCending '
             'if not given not sorting will be done'
    )
    parser.add_argument(
        '--blocks_index',
        metavar='PATH_TO_BLOCKS_INDEX_DIR',
        type=str,
        default=None,
        help='path to bitcoin core blocks/index LevelDB, used to convert block '
             'heights to dates (default: <datadir>/blocks/index next to chainstate)'
    )
    parser.add_argument(
        '--network',
        choices=sorted(NETWORKS),
        default='main',
        help='network the chainstate belongs to, selects address prefixes (default: main)'
    )
    a = parser.parse_args()

    if a.sort not in {None, 'ASC', 'DESC'}:
        parser.error('--sort can be only "ASC" or "DESC"')

    if a.keep_sqlite and not a.lowmem:
        parser.error('--keep_sqlite requires --lowmem')
    return a


def get_types(in_args):
    keep_types = set()
    if in_args.P2PKH:
        keep_types.add(0)
    if in_args.P2SH:
        keep_types.add(1)
    if in_args.P2PK:
        keep_types |= {2, 3, 4, 5}
    if in_args.P2WPKH:
        keep_types.add('p2wpkh')
    if in_args.P2WSH:
        keep_types.add('p2wsh')
    if in_args.P2TR:
        keep_types.add('p2tr')
    if in_args.other_witness:
        keep_types.add('other_witness')
    return keep_types


def iter_utxos(in_args, block_dates):
    """Yield one row per unspent output:
    (height, date, address, txid, value_satoshi, script_type).
    """
    for row in parse_ldb(
            fin_name=in_args.chainstate,
            version=in_args.bitcoin_version,
            types=get_types(in_args),
            block_dates=block_dates,
            network=in_args.network):
        if row[4] == 0:
            continue
        yield row


def in_mem(in_args, block_dates):
    """Buffer all rows in memory. Only needed when sorting without --lowmem."""
    rows = list(iter_utxos(in_args, block_dates))

    if in_args.sort == 'ASC':
        rows.sort(key=lambda r: r[4])
    elif in_args.sort == 'DESC':
        rows.sort(key=lambda r: r[4], reverse=True)

    for row in rows:
        yield row


def low_mem(in_args, block_dates):
    if in_args.keep_sqlite:
        dbfile = in_args.keep_sqlite
    else:
        fd, dbfile = tempfile.mkstemp()
        os.close(fd)

    try:
        with sqlite3.connect(dbfile) as conn:
            curr = conn.cursor()

            curr.execute('DROP TABLE IF EXISTS balance')

            curr.execute(
                """
                CREATE TABLE balance (
                        height BIGINT NOT NULL,
                        date TEXT NOT NULL,
                        address TEXT NOT NULL,
                        txid TEXT NOT NULL,
                        amount BIGINT NOT NULL,
                        script_type TEXT NOT NULL
                )
                """
            )

            curr.execute('BEGIN TRANSACTION')

            curr.executemany(
                'INSERT INTO balance (height, date, address, txid, amount, script_type) '
                'VALUES (?, ?, ?, ?, ?, ?)',
                iter_utxos(in_args, block_dates)
            )

            if in_args.sort is None:
                exp = 'SELECT * FROM balance'
            elif in_args.sort == 'ASC':
                exp = 'SELECT * FROM balance ORDER BY amount ASC'
            elif in_args.sort == 'DESC':
                exp = 'SELECT * FROM balance ORDER BY amount DESC'
            else:
                raise ValueError('invalid sort order: %s' % in_args.sort)

            for row in curr.execute(exp):
                yield row

            conn.commit()
            curr.close()
    finally:
        if not in_args.keep_sqlite and os.path.exists(dbfile):
            os.remove(dbfile)


if __name__ == '__main__':

    args = input_args()

    print('reading block index for block dates', file=sys.stderr)
    block_dates = load_block_dates(args.blocks_index, args.chainstate)
    print('found dates for %d blocks' % len(block_dates), file=sys.stderr)

    print('reading chainstate database', file=sys.stderr)
    if args.lowmem:
        add_iter = low_mem(args, block_dates)
    elif args.sort:
        # Sorting needs all rows before the first one can be written.
        print('buffering all rows in memory for --sort', file=sys.stderr)
        add_iter = in_mem(args, block_dates)
    else:
        # Default: stream straight to disk, no big in-memory buffer.
        add_iter = iter_utxos(args, block_dates)

    written = 0
    with open(args.out, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(('height', 'date', 'address', 'txid', 'value_satoshi', 'type'))
        for row in add_iter:
            writer.writerow(row)
            written += 1
            if written % 1_000_000 == 0:
                progress('written rows: %d' % written)
    print('\nwritten %d rows to %s' % (written, args.out), file=sys.stderr)
