"""Blocks for the mock node's Explorer: the two real blocks in tests/fixtures (the genesis block and
block 138,725 with the BitLen tribute), and made-up blocks at the mock's recent heights, built in
Bitcoin Core's raw format so the app reads them as it reads a real node's.

The made-up blocks have a coinbase with a pool tag, a few hundred payments, a message in an
OP_RETURN, a swap order like the ones in today's blocks, and a few lines of text written into
outputs the way people did before OP_RETURN.
"""

import hashlib
import random
import struct
from pathlib import Path

from src import explorer

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
REAL_HEIGHTS = (0, 138_725)
TXS_MAX = 400
MESSAGE = b"Hello from the mock node. Running your own node is the best way to read the chain."
SWAP_ORDER = b"=:ETH.ETH:0x5b2a0c4d1e8f9a7b3c6d2e1f0a9b8c7d6e5f4a3b:1234567/1/0"
OUTPUT_LINES = (b"  Don't trust,      ", b"     verify.        ", b"  -- run a node --  ")


def _sha256d(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def _varint(n: int) -> bytes:
    if n < 0xFD:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + n.to_bytes(2, "little")
    return b"\xfe" + n.to_bytes(4, "little")


def _push(data: bytes) -> bytes:
    return bytes([len(data)]) + data if len(data) <= 0x4B else b"\x4c" + bytes([len(data)]) + data


def _tx(inputs: list[tuple[bytes, int, bytes]], outputs: list[tuple[int, bytes]], witness: bool) -> bytes:
    body = _varint(len(inputs))
    for prev, index, script in inputs:
        body += prev + struct.pack("<I", index) + _varint(len(script)) + script + b"\xff\xff\xff\xff"
    body += _varint(len(outputs))
    for value, script in outputs:
        body += struct.pack("<q", value) + _varint(len(script)) + script
    if not witness:
        return struct.pack("<i", 2) + body + bytes(4)
    # Each input's witness: a signature and a public key, as a P2WPKH spend has
    signature = b"\x02\x47" + bytes(71) + b"\x21" + bytes(33)
    return struct.pack("<i", 2) + b"\x00\x01" + body + signature * len(inputs) + bytes(4)


def _p2wpkh(rng: random.Random) -> bytes:
    return b"\x00\x14" + rng.randbytes(20)


def _p2pkh(data: bytes) -> bytes:
    return b"\x76\xa9\x14" + data + b"\x88\xac"


def made_up_block(height: int, timestamp: int, tx_count: int) -> bytes:
    """A block in raw form; the same height always gives the same block."""
    rng = random.Random(height)
    coinbase_script = _push(height.to_bytes(4, "little")) + _push(b"/Mock Pool/") + _push(rng.randbytes(8))
    reward = (50 * 100_000_000 >> (height // 210_000)) + rng.randint(1_000_000, 9_000_000)
    txs = [_tx([(bytes(32), 0xFFFFFFFF, coinbase_script)], [(reward, _p2wpkh(rng))], witness=False)]
    special = {
        3: [(0, b"\x6a" + _push(MESSAGE)), (rng.randint(10_000, 90_000), _p2wpkh(rng))],
        5: [(0, b"\x6a" + _push(SWAP_ORDER)), (rng.randint(10_000, 90_000), _p2wpkh(rng))],
        8: [(546, _p2pkh(line)) for line in OUTPUT_LINES],
    }
    for position in range(1, max(2, min(tx_count, TXS_MAX))):
        inputs = [(rng.randbytes(32), rng.randint(0, 3), b"") for _ in range(rng.choice((1, 1, 1, 2, 3)))]
        outputs = special.get(position) or [
            (rng.randint(5_000, 50_000_000), _p2wpkh(rng)) for _ in range(rng.choice((1, 2, 2, 2, 3)))
        ]
        txs.append(_tx(inputs, outputs, witness=position not in special))
    header = header_of(height, timestamp)
    return header + _varint(len(txs)) + b"".join(txs)


def header_of(height: int, timestamp: int) -> bytes:
    rng = random.Random(height * 7919)
    return struct.pack(
        "<i32s32sIII", 0x2000_0000, rng.randbytes(32), rng.randbytes(32), timestamp, 0x17027726, rng.getrandbits(32)
    )


def block_hash(header: bytes) -> str:
    return _sha256d(header[:80])[::-1].hex()


def real_blocks() -> dict[int, bytes]:
    return {height: (FIXTURES / f"block-{height}.bin").read_bytes() for height in REAL_HEIGHTS}


def all_txs(raw: bytes) -> list[tuple[dict, bytes]]:
    """Each transaction of a block with its raw bytes."""
    reader = explorer._Reader(raw)
    reader.take(80)
    out = []
    for _ in range(reader.varint()):
        start = reader.at
        tx = explorer._read_tx(reader)
        out.append((tx, raw[start : reader.at]))
    return out


def _script_view(script: bytes, rng: random.Random) -> dict:
    """scriptPubKey as Bitcoin Core describes it. The addresses are made up: only the shape is right."""
    view = {"hex": script.hex()}
    if script[:1] == b"\x6a":
        return view | {"type": "nulldata"}
    if script[:2] == b"\x00\x14":
        return view | {"type": "witness_v0_keyhash", "address": "bc1q" + script[2:].hex()[:38]}
    if script[:3] == b"\x76\xa9\x14":
        return view | {"type": "pubkeyhash", "address": "1" + script[3:23].hex()[:33]}
    if script[:2] == b"\x51\x20":
        return view | {"type": "witness_v1_taproot", "address": "bc1p" + script[2:].hex()[:58]}
    return view | {"type": "nonstandard"}


def verbose_tx(tx: dict, raw_tx: bytes, block: str, height: int, tip: int, timestamp: int) -> dict:
    """What getrawtransaction gives with verbosity 2 and the block's hash."""
    rng = random.Random(tx["txid"])
    outputs = [
        {"value": value / 1e8, "n": n, "scriptPubKey": _script_view(script, rng)}
        for n, (value, script) in enumerate(tx["outputs"])
    ]
    paid = sum(value for value, _ in tx["outputs"])
    vsize = (tx["weight"] + 3) // 4
    if tx["coinbase"]:
        inputs, fee = [{"coinbase": tx["inputs"][0][2].hex(), "sequence": 4294967295}], None
    else:
        fee = vsize * rng.randint(2, 30)
        spent = [paid + fee] if len(tx["inputs"]) == 1 else []
        if not spent:
            cuts = sorted(rng.randint(1, paid + fee - 1) for _ in range(len(tx["inputs"]) - 1))
            spent = [b - a for a, b in zip([0, *cuts], [*cuts, paid + fee], strict=True)]
        inputs = [
            {
                "txid": prev[::-1].hex(),
                "vout": index,
                "prevout": {
                    "value": value / 1e8,
                    "height": height - rng.randint(1, 5000),
                    "scriptPubKey": _script_view(_p2wpkh(rng), rng),
                },
            }
            for (prev, index, _), value in zip(tx["inputs"], spent, strict=True)
        ]
    answer = {
        "txid": tx["txid"],
        "size": tx["size"],
        "vsize": vsize,
        "weight": tx["weight"],
        "version": struct.unpack("<i", raw_tx[:4])[0],
        "locktime": struct.unpack("<I", raw_tx[-4:])[0],
        "vin": inputs,
        "vout": outputs,
        "hex": raw_tx.hex(),
        "blockhash": block,
        "confirmations": tip - height + 1,
        "time": timestamp,
        "blocktime": timestamp,
    }
    return answer | ({"fee": fee / 1e8} if fee is not None else {})
