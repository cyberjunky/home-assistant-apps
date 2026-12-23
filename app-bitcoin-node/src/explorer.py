"""Reading a block as Bitcoin Core stores it, for the Explorer page.

The node sends a block as its raw bytes (getblock with verbosity 0): a few megabytes at most, where
the decoded form is many times that and would take the node's memory as well. This module reads the
transactions from those bytes, and the text people have written into the chain:

- the coinbase: the miner's own words, starting with the genesis block's newspaper headline;
- OP_RETURN outputs: the usual place for a message since 2014;
- the outputs themselves: before OP_RETURN, text was written into fake addresses and keys, one
  piece per output (the BitLen tribute in block 138,725 has a line of its ASCII art in each).

Random data is mostly not printable, so text is only taken where nearly all of it is.
"""

import hashlib
import re
import struct

# Text found in one block, at most; the rest is left out. Sentences and the notes that services
# write for machines (swap orders, hashes, references) are counted apart, so the notes can't crowd out the rest
WORDS_MAX = 60
NOTES_MAX = 100
TEXT_CHARS_MAX = 8000
NOTE_CHARS_MAX = 200
# Data in the outputs of one transaction counts as text when this share of it is printable.
# Random bytes are printable about 37% of the time, so a short piece needs more to count
SHARE_SHORT, SHARE_LONG, LONG = 0.9, 0.75, 60
LINE_SHARE = 0.6
OUTPUT_TEXT_MIN = 20
OP_RETURN_TEXT_MIN = 3
COINBASE_RUN_MIN = 4
# Tags in a coinbase that signal support for an upgrade and name no miner
VOTES = {"P2SH", "NYA"}
TXS_PER_PAGE = 50
OP_RETURN = 0x6A


class BlockError(ValueError):
    """The bytes are not a whole block."""


def _sha256d(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.at + count > len(self.data):
            raise BlockError("the block ends too early")
        piece = self.data[self.at : self.at + count]
        self.at += count
        return piece

    def u8(self) -> int:
        return self.take(1)[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def varint(self) -> int:
        first = self.u8()
        if first < 0xFD:
            return first
        return int.from_bytes(self.take({0xFD: 2, 0xFE: 4, 0xFF: 8}[first]), "little")


def pushes(script: bytes) -> list[bytes]:
    """The data a script pushes, in order; opcodes are skipped. A push cut short ends the list."""
    out, at = [], 0
    while at < len(script):
        op = script[at]
        at += 1
        if 0x01 <= op <= 0x4B:
            size = op
        elif op in (0x4C, 0x4D, 0x4E):
            width = {0x4C: 1, 0x4D: 2, 0x4E: 4}[op]
            if at + width > len(script):
                break
            size = int.from_bytes(script[at : at + width], "little")
            at += width
        else:
            continue
        if at + size > len(script):
            break
        out.append(script[at : at + size])
        at += size
    return out


def _printable(char: str) -> bool:
    return char in "\n\t" or (char.isprintable() and char != "\ufffd")


def as_text(data: bytes) -> tuple[str, float]:
    """The bytes as text, with what cannot be shown as a middle dot, and the share that could be shown."""
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if not text:
        return "", 0.0
    good = sum(1 for char in text if _printable(char))
    return "".join(char if _printable(char) else "·" for char in text), good / len(text)


def coinbase_text(script: bytes) -> str:
    """The printable runs in a coinbase's script: the miner's tag, and in the genesis block a headline.

    Miners put their text in without pushing it as a script should, so the bytes are searched as they are."""
    runs = []
    for match in re.finditer(rb"[\x20-\x7e]{%d,}" % COINBASE_RUN_MIN, script):
        run = match.group()
        # A push's length can look like a letter: the E (69) before the 69 characters of block 0's headline
        if run[0] == len(run) - 1:
            run = run[1:]
        runs.append(" ".join(run.decode().split()))
    return " ".join(run for run in runs if run)


def miner_tag(text: str) -> str:
    """The pool's name from a coinbase text, as pools write it: between slashes."""
    # Not a date like 03/Jan/2009, and not the upgrades miners voted for
    tags = re.findall(r"(?<![0-9])/([^/]{2,40})/(?![0-9])", text)
    return next((tag.strip() for tag in tags if tag.strip() and tag.strip() not in VOTES), "")


def op_return_text(script: bytes) -> str:
    if not script or script[0] != OP_RETURN:
        return ""
    data = b"".join(pushes(script[1:]))
    text, share = as_text(data)
    return text.strip() if len(text.strip()) >= OP_RETURN_TEXT_MIN and share >= SHARE_SHORT else ""


def outputs_text(scripts: list[bytes]) -> str:
    """Text written into the outputs of one transaction: each output's data a line of it."""
    lines = [b"".join(pushes(s)) for s in scripts if s and s[0] != OP_RETURN]
    data = b"".join(lines)
    if len(data) < OUTPUT_TEXT_MIN:
        return ""
    _, share = as_text(data)
    if share < (SHARE_SHORT if len(data) < LONG else SHARE_LONG):
        return ""
    # An output that pays someone sits among the text now and then: its line is left out
    shown = [as_text(line.rstrip(b"\x00")) for line in lines]
    return "\n".join(text.rstrip() for text, share in shown if share >= LINE_SHARE).strip("\n")


def has_words(text: str) -> bool:
    """Whether a text has two words in a row in it, as people write, and not only a code or a hash."""
    return re.search(r"[^\W\d_]{2,}[,.;:!?'\"]?\s+[^\W\d_]{2,}", text) is not None


def _read_tx(reader: _Reader) -> dict:
    start = reader.at
    version = reader.take(4)
    # A segwit transaction has a marker 0 and a flag 1 where the input count would be
    segwit = reader.data[reader.at : reader.at + 2] == b"\x00\x01"
    if segwit:
        reader.take(2)
    body_start = reader.at
    inputs = []
    for _ in range(reader.varint()):
        prev = reader.take(32)
        index = reader.u32()
        script = reader.take(reader.varint())
        reader.take(4)
        inputs.append((prev, index, script))
    outputs = []
    for _ in range(reader.varint()):
        value = struct.unpack("<q", reader.take(8))[0]
        outputs.append((value, reader.take(reader.varint())))
    body_end = reader.at
    if segwit:
        for _ in inputs:
            for _ in range(reader.varint()):
                reader.take(reader.varint())
    locktime = reader.take(4)
    size = reader.at - start
    base = 4 + (body_end - body_start) + 4
    weight = base * 3 + size
    txid = _sha256d(version + reader.data[body_start:body_end] + locktime)[::-1].hex()
    return {
        "txid": txid,
        "coinbase": len(inputs) == 1 and inputs[0][0] == bytes(32) and inputs[0][1] == 0xFFFFFFFF,
        "inputs": inputs,
        "outputs": outputs,
        "size": size,
        "weight": weight,
    }


def tx_texts(tx: dict) -> list[dict]:
    """What one transaction has written in it, each with where it was found."""
    found = []
    if tx["coinbase"]:
        text = coinbase_text(tx["inputs"][0][2])
        if text:
            found.append({"kind": "coinbase", "text": text})
    for _, script in tx["outputs"]:
        text = op_return_text(script)
        if text:
            found.append({"kind": "op_return", "text": text})
    text = outputs_text([script for _, script in tx["outputs"]])
    if text:
        found.append({"kind": "outputs", "text": text})
    return found


def read_block(raw: bytes) -> dict:
    """A block's header, a short line per transaction, and the text found in it."""
    if len(raw) < 81:
        raise BlockError("too short for a block")
    header = raw[:80]
    version, prev, merkle, timestamp, bits, nonce = struct.unpack("<I32s32sIII", header)
    reader = _Reader(raw)
    reader.take(80)
    txs, texts, notes, miner, coinbase = [], [], [], "", ""
    for position in range(reader.varint()):
        tx = _read_tx(reader)
        found = tx_texts(tx)
        for item in found:
            if item["kind"] == "coinbase":
                coinbase = item["text"]
                miner = miner_tag(coinbase)
                continue
            if has_words(item["text"]):
                if len(texts) < WORDS_MAX:
                    texts.append(
                        {**item, "txid": tx["txid"], "position": position, "text": item["text"][:TEXT_CHARS_MAX]}
                    )
            elif len(notes) < NOTES_MAX:
                notes.append({**item, "txid": tx["txid"], "position": position, "text": item["text"][:NOTE_CHARS_MAX]})
        txs.append(
            {
                "txid": tx["txid"],
                "position": position,
                "coinbase": tx["coinbase"],
                "inputs": len(tx["inputs"]),
                "outputs": len(tx["outputs"]),
                "value": sum(value for value, _ in tx["outputs"]) / 1e8,
                "size": tx["size"],
                "vsize": (tx["weight"] + 3) // 4,
                "weight": tx["weight"],
                "text": bool(found) and not tx["coinbase"],
            }
        )
    if reader.at != len(raw):
        raise BlockError("bytes left after the last transaction")
    return {
        "hash": _sha256d(header)[::-1].hex(),
        "version": version,
        "prev": prev[::-1].hex(),
        "merkle": merkle[::-1].hex(),
        "time": timestamp,
        "bits": f"{bits:08x}",
        "nonce": nonce,
        "size": len(raw),
        # The header and the transaction count are counted four times, like everything outside the witnesses
        "weight": (reader.at - sum(t["size"] for t in txs)) * 4 + sum(t["weight"] for t in txs),
        "txs": txs,
        "texts": texts,
        "notes": notes,
        "coinbase_text": coinbase,
        "miner": miner,
    }


def read_tx_hex(hex_text: str) -> dict:
    """One transaction from its raw form in hex."""
    reader = _Reader(bytes.fromhex(hex_text))
    tx = _read_tx(reader)
    if reader.at != len(reader.data):
        raise BlockError("bytes left after the transaction")
    return tx


def page_of(txs: list[dict], page: int) -> tuple[list[dict], int, int]:
    """One page of the transaction list, the page asked for (kept in range) and the number of pages."""
    pages = max(1, -(-len(txs) // TXS_PER_PAGE))
    page = min(max(0, page), pages - 1)
    return txs[page * TXS_PER_PAGE : (page + 1) * TXS_PER_PAGE], page, pages
