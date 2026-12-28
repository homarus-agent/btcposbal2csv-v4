# btcposbal2csv

Dump Bitcoin addresses with positive balance from the UTXO set.

This is educational proof-of-concept code based on
[graymauser/btcposbal2csv](https://github.com/graymauser/btcposbal2csv). It reads a
Bitcoin Core chainstate LevelDB and writes one row per unspent output with a
positive value to a CSV file.

## Requirements and installation

- Python 3.12 (see `pyproject.toml`)
- External packages: `plyvel` and `base58` (`hashlib` and `sqlite3` are part of the
  Python standard library; on Windows use `plyvel-win32` instead of `plyvel`)

Install with [uv](https://docs.astral.sh/uv/):

```
uv sync
```

Or with pip:

```
pip install -r requirements.txt
```

## Tests

Run the stdlib test suite with:

```
python -m unittest discover
```

The tests cover the chainstate decoders against synthetic golden vectors, address
derivation on all supported networks, and a full CSV export from a small synthetic
chainstate.

## Usage

Copy the chainstate created by [Bitcoin Core](https://bitcoin.org/en/bitcoin-core/)
and stop the node before running this tool; reading a live database can corrupt it.
Then pass the relative path to the chainstate directory and output CSV:

```
python btcposbal2csv.py -h
python btcposbal2csv.py ./chainstate ./addresses_with_balance.csv
```

Include P2PK outputs (excluded by default):

```
python btcposbal2csv.py ./chainstate ./addresses_with_balance.csv --P2PK True
```

### Output format

One row is written per unspent output; balances are **not** aggregated per address.

```
height,date,address,txid,value_satoshi,type
300,2009-01-13,<address>,<txid>,5000000000,p2pk
```

| Column | Meaning |
| --- | --- |
| `height` | Height of the block that created the output |
| `date` | UTC date of that block (`YYYY-MM-DD`) |
| `address` | Address derived from the output script (for P2PK, from the public key) |
| `txid` | Transaction ID in big-endian hex |
| `value_satoshi` | Output value in satoshis (zero-value outputs are skipped) |
| `type` | `p2pkh`, `p2sh`, `p2pk`, `p2wpkh`, `p2wsh`, `p2tr`, or `witness_vN` |

Native segwit addresses use BIP173 (bech32 for v0) and BIP350 (bech32m for v1+),
including taproot. Nested segwit is reported as `p2sh` because that is the actual
address in the output script.

`date` is read from the block index at `blocks/index` next to the `chainstate`
directory. Use `--blocks_index` to point elsewhere; if it cannot be found, `date` is
left empty.

### Options

| Option | Description |
| --- | --- |
| `--bitcoin_version` | Bitcoin Core version that created the chainstate, `0.08`–`0.15` (default `0.15`) |
| `--P2PKH`, `--P2SH`, `--P2PK` | Include output types; P2PKH/P2SH default to `True`, P2PK to `False` |
| `--P2WPKH`, `--P2WSH`, `--P2TR` | Include native segwit v0 and taproot outputs; all default to `True` |
| `--other_witness` | Include witness versions 2–16 (default `False`) |
| `--sort ASC\|DESC` | Sort rows by `value_satoshi` (unsorted by default; buffers all rows) |
| `--lowmem` | Stage rows in a temporary SQLite database instead of memory |
| `--keep_sqlite PATH` | With `--lowmem`, keep the SQLite database at `PATH` |
| `--blocks_index PATH` | Block index LevelDB used to resolve block dates |
| `--network main\|test\|regtest` | Network for address prefixes and bech32 HRP (`bc`, `tb`, `bcrt`; default `main`) |

Boolean flags accept `1`/`0`, `true`/`false`, or `yes`/`no`.

### Notes and limitations

- Some transactions/scripts are not understood or have no address and are skipped.
  The count and total satoshi of undecodable scripts are printed to stderr.
- The CSV reflects the chainstate on disk and will lag behind the network unless the
  node is stopped before running.
- Large chainstates contain hundreds of millions of outputs, so runs can take a long
  time and produce tens of GB. Sorting requires buffering all rows (memory or
  `--lowmem` SQLite).
- Progress is printed to stderr every 1,000,000 written rows and every 100,000 parsed
  transactions. The undecodable count only covers non-standard witness scripts or
  witness versions excluded with `--other_witness`.
- Missing or invalid chainstate/blocks-index paths fail with an error instead of
  silently creating an empty LevelDB.

## Converting to RIPEMD160

`convert2ripemd160.py` reads a CSV with an `address` column (or the old column 0
format) and appends a `ripemd` column to each row. Both current
(`height,date,address,txid,value_satoshi,type`) and old
(`address,value_satoshi,last_height`) headers are supported.

Output is CSV on stdout; warnings about malformed rows go to stderr and bad rows are
skipped. Mainnet, testnet, and regtest bech32 addresses are accepted. Legacy Base58
addresses produce the hash160; segwit addresses produce the witness program bytes
(20 or 32 bytes).

```
python convert2ripemd160.py ./addresses_with_balance.csv
```

## FAQ

- **Python version?** Python 3.12 (`pyproject.toml`); the original Python 2 code was
  ported.
- **Other coins?** Only BTC is supported. Direct derivatives such as LTC and BCH
  should be straightforward to add; others are less so.
- **Maintenance?** This is a small educational project. Fork it or open a PR for
  changes.

## Acknowledgement

The UTXO parsing builds on the
[bitcoin_tools](https://github.com/sr-gi/bitcoin_tools/) library. Support that project
if it is useful to you; tips for this utility can be sent to `<BTC_ADDRESS>`.

## Donations

If you find this project useful, you can support its development with Bitcoin.

```
bc1q6jskxdgjevhs407gw0th2k3tkzg092hsymu72d
```

Scan or tap:

![Bitcoin donation QR code](bc1q6jskxdgjevhs407gw0th2k3tkzg092hsymu72d.png)

## Disclaimer

Educational software, provided as-is with no warranties. Use at your own risk.