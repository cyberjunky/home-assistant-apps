"""The Explorer: reading raw blocks (two real ones from the chain, and the mock's made-up ones), the
text found in them, and the lookups by height, hash and transaction id against the mock node."""

from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from src import bitcoin, explorer
from src.config import Config
from src.database import Database
from src.node import Node
from src.webui import WebUI
from tests.test_bitcoin_node import mock, read_once  # noqa: F401  (mock is a fixture)
from tools import mock_chain

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GENESIS = "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"
BITLEN = "0000000000000798115f302cb5f71cfc4146b0f21b61f1461537e91dfe28483c"


def test_the_genesis_block():
    block = explorer.read_block((FIXTURES / "block-0.bin").read_bytes())
    assert block["hash"] == GENESIS and block["prev"] == "0" * 64 and block["time"] == 1231006505
    assert block["bits"] == "1d00ffff" and block["nonce"] == 2083236893
    assert block["merkle"] == "4a5e1e4baab89f3a32518a88c31bc87f618f76673e2cc77ab2127b7afdeda33b"
    assert block["txs"][0]["txid"] == block["merkle"] and block["txs"][0]["coinbase"]
    assert block["txs"][0]["value"] == 50 and block["size"] == 285 and block["weight"] == 1140
    # The headline, without the push's length byte in front of it, and not a pool called "Jan"
    assert block["coinbase_text"] == "The Times 03/Jan/2009 Chancellor on brink of second bailout for banks"
    assert block["miner"] == "" and block["texts"] == [] and block["notes"] == []


def test_the_bitlen_tribute():
    block = explorer.read_block((FIXTURES / "block-138725.bin").read_bytes())
    assert block["hash"] == BITLEN and len(block["txs"]) == 92 and block["size"] == 41397
    [tribute] = block["texts"]
    lines = tribute["text"].split("\n")
    assert tribute["kind"] == "outputs" and tribute["position"] == 49 and block["txs"][49]["text"]
    # A line of the art in each output, from the first line to the last, and the outputs that pay left out
    assert lines[0] == "---BEGIN TRIBUTE---" and lines[-1] == "----END TRIBUTE----"
    assert 'LEN "rabbi" SASSAMA' in lines and " lWWWXX7   __   _ X" in lines and len(lines) == 76
    assert all(len(line) <= 20 for line in lines)


def test_text_is_told_from_random_data():
    assert explorer.pushes(bytes.fromhex("0014") + bytes(20)) == [bytes(20)]
    assert explorer.pushes(b"\x4c\x03abc\x4d\x02\x00hi") == [b"abc", b"hi"]
    assert explorer.pushes(b"\x05ab") == []  # cut short
    assert explorer.op_return_text(b"\x6a" + bytes([11]) + b"hello world") == "hello world"
    assert explorer.op_return_text(b"\x6a\x5d\x14" + bytes(range(20))) == ""  # a rune: not text
    assert explorer.op_return_text(b"\x6a\x04\xe2\x82\xbfs") == ""  # too short
    assert explorer.outputs_text([b"\x76\xa9\x14" + bytes(range(200, 220)) + b"\x88\xac"]) == ""
    assert explorer.has_words("Hello from the node") and explorer.has_words("pwm1:m:Anchoring your capital")
    assert not explorer.has_words("n5g:to:USDT(TRON):TXE2hhyfiFcMWrD99Z9jRHmY") and not explorer.has_words(
        "consolidate"
    )
    assert explorer.miner_tag("xx /Foundry USA Pool #dropgold/ yy") == "Foundry USA Pool #dropgold"
    assert explorer.miner_tag("Mined by AntPool") == ""
    # The first halving's miner, not the upgrade it voted for; and text put in without a proper push
    assert explorer.miner_tag(explorer.coinbase_text(b"\x03P4\x03\x06/P2SH/\x04\xac,\xb6P\x07/slush/")) == "slush"
    assert explorer.coinbase_text(b"\x03\xef\x9c\tR\xf0\x9f\x90\x9fNYTimes 09/Apr/2020  \x14Mined \x05\x00") == (
        "NYTimes 09/Apr/2020 Mined"
    )
    with pytest.raises(explorer.BlockError):
        explorer.read_block((FIXTURES / "block-0.bin").read_bytes()[:-3])
    assert explorer.page_of(list(range(120)), 9) == (list(range(100, 120)), 2, 3)
    assert explorer.page_of([], 0) == ([], 0, 1)


def test_a_made_up_block_reads_back():
    raw = mock_chain.made_up_block(900_000, 1_750_000_000, 2_500)
    block = explorer.read_block(raw)
    assert block["hash"] == mock_chain.block_hash(raw) and len(block["txs"]) == mock_chain.TXS_MAX
    assert block["miner"] == "Mock Pool" and block["size"] == len(raw)
    assert sum(t["weight"] for t in block["txs"]) < block["weight"] < 4 * len(raw)
    assert [t["text"].split("\n")[0] for t in block["texts"]] == [mock_chain.MESSAGE.decode(), "  Don't trust,"]
    assert [t["text"] for t in block["notes"]] == [mock_chain.SWAP_ORDER.decode()]
    # Segwit transactions: the id leaves the witness out, the virtual size counts it a quarter
    tx = block["txs"][1]
    assert tx["vsize"] < tx["size"] and len(tx["txid"]) == 64


async def test_explorer_lookups(mock, tmp_path):  # noqa: F811
    served, options = mock
    database = Database(tmp_path / "app.db")
    node = Node(Config.from_options(options), database, tmp_path)
    await read_once(node)
    client_ = node.bitcoin
    import aiohttp

    async with aiohttp.ClientSession(headers=client_.auth_headers()) as session:
        client_._session = session
        latest = await client_.explore("")
        assert latest["kind"] == "block" and latest["block"]["height"] == served.tip
        assert latest["block"]["confirmations"] == 1 and latest["block"]["next"] is None
        assert latest["block"]["miner"] == "Mock Pool" and latest["block"]["fees"] > 0
        assert latest["block"]["reward"] == pytest.approx(latest["block"]["fees"] + latest["block"]["subsidy"])
        assert len(latest["block"]["tx_page"]) == explorer.TXS_PER_PAGE and latest["block"]["pages"] == 8

        by_height = await client_.explore(f"{served.tip - 1:,}", page=7)
        assert by_height["block"]["next"] == latest["block"]["hash"] and by_height["block"]["page"] == 7
        assert by_height["block"]["prev"] == served.blocks[served.tip - 2]["blockhash"]

        tribute = await client_.explore(BITLEN)
        assert tribute["block"]["height"] == 138_725 and tribute["block"]["texts"][0]["position"] == 49
        assert (await client_.explore("0"))["block"]["hash"] == GENESIS

        txid = tribute["block"]["texts"][0]["txid"]
        tx = await client_.transaction(txid, BITLEN)
        assert tx["txid"] == txid and tx["height"] == 138_725 and tx["output_count"] == 78
        assert tx["texts"][0]["text"].startswith("---BEGIN TRIBUTE---") and tx["fee"] is not None
        assert (await client_.explore(txid))["tx"]["txid"] == txid  # the mock has txindex on

        message = next(t for t in latest["block"]["texts"] if t["kind"] == "op_return")
        tx = await client_.transaction(message["txid"], latest["block"]["hash"])
        assert tx["outputs"][0]["type"] == "nulldata" and tx["outputs"][0]["text"] == mock_chain.MESSAGE.decode()
        assert tx["fee_rate"] > 0 and tx["inputs"][0]["value"] > 0 and tx["confirmations"] == 1

        coinbase = await client_.transaction(latest["block"]["tx_page"][0]["txid"], latest["block"]["hash"])
        assert coinbase["inputs"][0]["coinbase"] and coinbase["fee"] is None

        for query, words in (
            (str(served.tip + 5), "no block"),
            ("hello", "Type a block height"),
            ("ab" * 32, "No block or transaction"),
            ("12" * 32, "No block or transaction"),  # a hash of digits only is not a height
            (str(served.tip - 190), "pruned"),
        ):
            with pytest.raises(bitcoin.NotFound, match=f"(?i){words}"):
                await client_.explore(query)
        client_.txindex = False
        with pytest.raises(bitcoin.NotFound, match="txindex=1"):
            await client_.explore("ab" * 32)

    async with (
        aiohttp.ClientSession(headers=client_.auth_headers()) as session,
        TestClient(TestServer(WebUI(0, node, database).app)) as client,
    ):
        client_._session = session
        answer = await (await client.get("/api/explore?q=138725")).json()
        assert answer["block"]["hash"] == BITLEN
        missing = await client.get("/api/explore?q=nonsense")
        assert missing.status == 404 and "Type a block height" in (await missing.json())["error"]
        tx = await (await client.get(f"/api/tx?txid={txid}&block={BITLEN}")).json()
        assert tx["kind"] == "tx" and tx["tx"]["txid"] == txid
        assert (await client.get("/api/tx?txid=xyz")).status == 404
        # Not a crash while the node is away
        client_.connected, client_.error = False, "no answer"
        for path in ("explore?q=1", f"tx?txid={txid}"):
            away = await client.get(f"/api/{path}")
            assert away.status == 404 and "does not answer" in (await away.json())["error"]
    database.close()
