# Brand attribution logos

Per the CoinGecko Brand Attribution Guide
(https://brand.coingecko.com/resources/attribution-guide), download the
actual SVG/PNG logos from the CoinGecko Brand Kit (do not reuse the
guide's sample images) and place them here:

- `coingecko-logo.svg` (or `coingecko-logo.png`)
- `geckoterminal-logo.svg` (or `geckoterminal-logo.png`)

The app serves these whitelisted filenames at `/assets/…` and
resolves them server-side into every attribution block automatically
(no JS probe flash). Until the Brand Kit files are dropped in, the
official site favicon brand symbol (unmodified) is fetched once
server-side and served same-origin as `coingecko-logo.ico` /
`geckoterminal-logo.ico`, hyperlinked the same way ("Data powered
by" CoinGecko / "On-chain data powered by" GeckoTerminal) —
hotlinking the favicon left the logo blank in headless renders.
