# LongTail — Solana token due-diligence agent

Superteam Earn · Long Tail: AI Agents with CoinGecko Data.
Built during the hackathon window (from 1 Dec 2026).

Type a ticker (JUP), a Solana mint address, or a CoinGecko coin id. The agent pulls live CoinGecko market data, resolves the
Solana mint from CoinGecko platforms, then reads that mint directly from
Solana mainnet — supply, mint/freeze authority, holder concentration —
and writes a short memo where every figure is traceable to its source.
Risk flags cover thin turnover, FDV dilution overhang, sharp 24h moves,
live mint/freeze authority, and top-holder concentration.

![LongTail agent on desktop — CoinGecko-style live price, 7d sparkline, market stats, Solana onchain checks and grounded memo](superteam-coingecko-desktop.png)

<img src="superteam-coingecko-mobile-full.png" width="390" alt="LongTail agent on mobile — CoinGecko-style live price, market stats, Solana onchain checks and grounded memo">

Live demo: https://longtail-coingecko-agent-production.up.railway.app
Demo video: https://youtu.be/u-zS1D1pDUQ

## Run it

No dependencies — Python 3.10+ standard library only.

```bash
cp .env.example .env   # optional; the app also runs keyless
python3 app.py         # http://localhost:8000
python3 -m unittest -v # 14 tests
```

Docker / hosted (Railway, Render, Fly — binds `0.0.0.0:$PORT`):

```bash
docker build -t longtail . && docker run -p 8000:8000 longtail
```

API: `GET /api/bonk`, `GET /api/jupiter-exchange-solana`, `GET /healthz`.

## How CoinGecko API is used

CoinGecko data is the core of the product:

- `GET /coins/{id}` — live price, market cap, FDV, 24h volume, 24h/7d
  change, ATH, supplies, 7d sparkline, categories, and the Solana mint
  from `platforms.solana`.
- `GET /coins/markets?category=…` — same-category comparables shown
  next to the memo.
- Optional `COINGECKO_API_KEY` (demo/analyst) via environment only —
  never committed. Keyless public API works with lower limits.
- Attribution: "Data by CoinGecko" is shown wherever data appears.

## How Solana is used

Meaningful onchain reads on Solana mainnet for the exact mint CoinGecko
lists:

- `getAccountInfo` (jsonParsed) — decimals, mint authority, freeze
  authority. A live mint authority means supply can be inflated; a live
  freeze authority means accounts can be frozen. Both are risk flags.
- `getTokenSupply` — real onchain supply, cross-checked in the memo.
- `getTokenLargestAccounts` — top-5 holder concentration (best effort:
  some public RPCs refuse this heavy call; the agent then says so
  honestly instead of inventing a number).
- Public RPCs rate-limit, so the agent tries each configured endpoint
  once and stops — it never hammers. `SOLANA_RPC_URL` overrides.
- Every result links the mint to Solscan for independent verification.

## Honest limits

- A "CLEAN CHECKS" verdict means no red flag from these checks. It is
  not a buy signal and not financial advice.
- Holder concentration may be missing on a given run (public RPC
  refusal) — the memo states that plainly.
- Coins with no Solana mint in CoinGecko get a market memo only, and
  the agent says no onchain check was possible.

## What was built from 1 Dec 2026

The whole project: CoinGecko integration, Solana RPC onchain checks,
risk-flag engine, grounded memo generation, CoinGecko-style web UI (live price, 7d sparkline, market stats), tests,
Dockerfile, screenshots, and demo video.
