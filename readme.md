## Dump Bitcoin unspent outputs with positive balance

Simple utility to list all bitcoin unspent outputs with a positive balance. It works by analysing the current unspent transaction output set (UTXO) and writing one row per output to a csv file.

#### Prequisities:
python 3.12 (see `pyproject.toml`; run with `uv run python ...`)  
pip

#### To install:  
run pip install -r requirements.txt

or install following packages with pip manualy

for linux：
* plyvel
* base58
* sqlite3

for windows：
* plyvel-win32
* base58
* pysqlite3

#### Usage
To use this script, you will need copy of chainstate database as created by [bitcoin core](https://bitcoin.org/en/bitcoin-core/)
 client. I've not tried different clients.

To get the current unspent outputs, let the full node client sync with the network. 
**Stop** the bitcoin-core client before running this utility. If you not stop the client, the database might get corrupted.  
Then run this program with path to chainstate directory (usualy $HOME/.bitcoin/chainstate).

Show help
```
python btcposbal2csv.py -h
```
#### Example:  
The following will read from `/home/USER/.bitcoin/chainstate`, and write result to `/home/USER/addresses_with_balance.csv`.
```
python btcposbal2csv.py /home/USER/.bitcoin/chainstate /home/USER/addresses_with_balance.csv
```

##### Output format
One row is written per unspent output (balances are **not** aggregated per address), with these columns:
```
height,date,address,txid,value_satoshi,type
300,2009-01-13,1Pi8agZKamjLJxfeGRUpGWGQimb8N21Hig,bc15f9dcbe637c187bb94247057b14637316613630126fc396c22e08b89006ea,5000000000,p2pk
```

| column | meaning |
| --- | --- |
| `height` | height of the block the output was created in |
| `date` | UTC date of that block (`YYYY-MM-DD`) |
| `address` | address derived from the output script (for P2PK, from the public key) |
| `txid` | transaction id in the usual big-endian hex representation |
| `value_satoshi` | value of this output in satoshis (zero-value outputs are skipped) |
| `type` | `p2pkh`, `p2sh`, `p2pk`, `p2wpkh`, `p2wsh`, `p2tr` or `witness_vN` |

Native segwit outputs are encoded per BIP173 (bech32 for v0) and BIP350 (bech32m for v1+), so
taproot addresses (`bc1p...`) are correct. Nested segwit is reported as `p2sh`, since that is
the actual address in the output script.

`date` is read from the block index, which bitcoin core keeps in `blocks/index` next to the
`chainstate` directory (i.e. `<datadir>/blocks/index`). Use `--blocks_index` to point at it
explicitly if it lives elsewhere; if it cannot be found the date column is left empty.

P2PK outputs are excluded by default. To include them and get rows like the example above:
```
python btcposbal2csv.py /home/USER/.bitcoin/chainstate /home/USER/addresses_with_balance.csv --P2PK True
```

##### Options
* `--bitcoin_version` - version of bitcoin core that created the chainstate, `0.08` - `0.15`, default `0.15`.
* `--P2PKH`, `--P2SH`, `--P2PK` - include the corresponding output types. P2PKH and P2SH default to `True`, P2PK to `False`.
* `--P2WPKH`, `--P2WSH`, `--P2TR` - include native segwit v0 and taproot outputs; all default to `True`.
* `--other_witness` - include witness versions 2-16, default `False`.
* Boolean flags accept `1`/`0`, `true`/`false` or `yes`/`no`.
* `--sort ASC|DESC` - sort the output rows by `value_satoshi`; unsorted by default. Sorting has to buffer all rows before writing starts (in memory, or in sqlite with `--lowmem`), so it needs a lot of disk/RAM on a large UTXO set.
* `--lowmem` - stage rows in a temporary sqlite database instead of in memory; useful together with `--sort` or `--keep_sqlite`. Without it the unsorted output streams straight to the csv file.
* `--keep_sqlite PATH` - with `--lowmem`, keep the sqlite database at `PATH` instead of deleting it.
* `--blocks_index PATH` - path to the block index LevelDB used to resolve block dates.

##### Notice
* The output may not be complete as there are some transactions which are not understood by the decoding lib, or that which do not have "address" at all. Such transactions are not processed. Number of them and the total ammount in such transactions is displayed after the analysis.  
* The output csv file only reflects the chainstate leveldb at your disk. So it will always be few blocks behind the network as you need to stop the bitcoin-core client.
* A large chainstate contains hundreds of millions of outputs, so the run can take a long time even without sorting. Progress is printed every 1,000,000 written rows and the resulting csv can be tens of GB.
* The "unable to decode" count at the end of the parsing phase now only covers scripts that are not standard witness programs (or witness versions you excluded with `--other_witness`); those outputs are skipped.

#### Converting to RIPEMD160
Per request, I'm adding script which is able to convert BTC address to RIPEMD160 representation.
The address column is detected from the csv header, so this works with both the current
(`height,date,address,txid,value_satoshi,type`) and the old
(`address,value_satoshi,last_height`) format. RIPEMD160 is appended as a new column. Output goes to stdout.

Example:
```
python convert2ripemd160.py /home/USER/addresses_with_balance.csv
```

#### Acknowledgement
This utility builds on very nice [bitcoin_tools](https://github.com/sr-gi/bitcoin_tools/) lib,
 which does the UTXO parsing.
 
 #### Support
If you like this utility, please consider supporting the bitcoin_tools library which does all the heavy lifting.

If this particular functionality made your life easier you can support coffee consumption in BTC 
1FxC1mgJkad63beJcECfZMRaFSf4PBLr2f.

## FAQ
- Which python version? Python 3.12 (see `pyproject.toml`); the original python 2 code has been ported.
- Can this be used for coin XYZ? Currently only BTC is supported. The direct BTC derivatives (LTC, BCH, and others) should be fairly straitforward to add, other not so much.
- Currently this library is not actively developed. It is sufficient for my usecase. If you want some feature added, fork it, open PR, etc. Should some tips come in my way I would be much more inclined to develop this project more actively.
