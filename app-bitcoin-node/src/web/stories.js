// Bitcoin Node dashboard - blocks with a story, offered on the Explorer page. Main chain only.
// Amounts and dates were checked against the blocks themselves.
const STORIES = [
    {height: 0, year: 2009, title: 'The first block', text: 'Satoshi Nakamoto put a newspaper headline of that day in it: The Times of 3 January 2009, about a second bailout for banks. Its 50 BTC can never be spent.'},
    {height: 170, year: 2009, title: 'The first payment', text: 'Satoshi sent 10 BTC to Hal Finney as a test, and got 40 BTC back as change. Every block before this one held only the miner\'s reward.'},
    {height: 57043, year: 2010, title: 'The pizza', text: 'Laszlo Hanyecz paid 10,000 BTC for two pizzas on 22 May 2010. That day is still celebrated as Bitcoin Pizza Day.'},
    {height: 74638, year: 2010, title: '184 billion bitcoin', text: 'A bug let someone create 184 billion BTC in block 74,638. A fix came within hours and the chain was built again without it. This is the replacement: the block with the billions is no longer part of the chain.'},
    {height: 124724, year: 2011, title: 'One satoshi short', text: 'The miner claimed 49.99999999 BTC instead of 50, and left the fees too. What a miner doesn\'t claim is never created, so these coins will never exist.'},
    {height: 138725, year: 2011, title: 'A portrait of Len', text: 'A tribute to the cryptographer Len Sassaman by Dan Kaminsky and Travis Goodspeed: ASCII art written into fake addresses, a line in each. Below it is a portrait of Ben Bernanke, then head of the US central bank.'},
    {height: 150951, year: 2011, title: 'The Mt. Gox typo', text: 'A programming error at the Mt. Gox exchange sent 2,609 BTC to scripts that nobody can ever unlock. The coins are still there, out of reach.'},
    {height: 210000, year: 2012, title: 'The first halving', text: 'From this block on, a miner got 25 new BTC instead of 50. It happens every 210,000 blocks.'},
    {height: 230009, year: 2013, title: 'The white paper', text: 'One transaction holds the whole Bitcoin white paper as a PDF, cut up over its 948 outputs. A PDF is not plain text, so it can\'t be read here: it is the largest transaction in the list.'},
    {height: 501726, year: 2017, title: 'Worked for nothing', text: 'This miner found a block and claimed a reward of zero. The 12.5 BTC were never created.'},
    {height: 629999, year: 2020, title: 'Another headline', text: 'The last block before the third halving. Its miner answered block 0 with a headline of its own: The New York Times on a 2.3 trillion dollar injection. See the coinbase text.'},
    {height: 709632, year: 2021, title: 'Taproot', text: 'The block where the Taproot upgrade took effect. People left greetings in it, starting with a carrot.'},
    {height: 774628, year: 2023, title: 'The wizard', text: 'A single transaction fills almost this whole block of nearly 4 MB: a picture of a wizard, stored as an inscription. It paid no fee at all, so it went straight to a miner.'},
    {height: 807057, year: 2023, title: 'The 19.8 BTC mistake', text: 'A bug made the company Paxos pay a fee of 19.8 BTC, about half a million dollars, on one small payment. The miner, F2Pool, gave it back.'},
    {height: 840000, year: 2024, title: 'The costliest space', text: 'The fourth halving cut the reward to 3.125 BTC. So many people wanted to be in this block that they paid 37.6 BTC in fees.'},
];
