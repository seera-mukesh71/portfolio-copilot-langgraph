# 📈 Portfolio Copilot

**A multi-agent AI trading assistant that researches stocks the way an investment team would, sizes every trade with strict risk rules, and never places an order without your approval.**

Built with LangGraph, Groq-hosted LLMs, Alpaca (paper trading), Financial Modeling Prep, and Weaviate vector memory.

> ⚠️ Runs on **Alpaca paper trading** (simulated money). This is a research and learning project, not financial advice.

---

## What it does

You give it a watchlist (e.g. `AAPL, MSFT, TSLA`). For each stock, Portfolio Copilot:

1. **Pulls market data:** 60 days of daily prices, plus RSI, MACD, Bollinger Bands, ATR (volatility) and volume.
2. **Gets three independent opinions in parallel:**
   - 📉 **Technical analyst:** momentum, trend and overbought/oversold signals.
   - 🏦 **Fundamental analyst:** valuation and financial health (P/E, PEG, debt/equity, ROE, current ratio).
   - 📰 **News analyst:** sentiment from the latest headlines about the company.
3. **Synthesizes a final view.** A senior "portfolio manager" agent weighs the three opinions, lowers its confidence when they disagree, and **looks up similar past setups from memory**, including whether those past trades made or lost money.
4. **Applies risk rules.** It sizes the position, sets a volatility-based stop loss and take profit, and blocks the trade if confidence is too low or you're already fully exposed.
5. **Asks you.** If a trade passes every check, it pauses and shows you the full reasoning: entry, stop, target, reward-to-risk, max loss and position size. **Nothing executes until you click Approve.**
6. **Executes safely.** Right before submitting, it re-checks the live price and your exposure (prices may have moved while you were deciding), then places a **bracket order** with the stop and target attached.
7. **Learns from results.** When trades close, realized P&L is written back to memory, so future decisions on similar setups are informed by what actually happened.

## How it helps you make better decisions

| Common investing mistake | How the copilot addresses it |
|---|---|
| **Tunnel vision:** reacting to one signal, like a headline or a chart pattern | Every decision combines technical, fundamental *and* news views, and disagreement explicitly lowers confidence. |
| **Emotional or impulsive trades** | Trades only reach you after passing objective rules: a minimum 60% confidence and a clear bullish/bearish signal. "Neutral" means no trade. |
| **Position sizes too big** | Exposure is capped at 10% of equity per symbol, counting pending orders too, so you can't double up by accident. |
| **No exit plan** | Every entry is a bracket order with a stop loss (1.5× ATR) and take profit (3× ATR): a 2:1 reward-to-risk that adapts to how volatile the stock is. |
| **Acting on stale information** | If the price drifts more than 2% between the proposal and your approval, the order is aborted. |
| **Repeating the same mistakes** | Vector memory retrieves similar past situations and their real P&L, and past losing setups reduce confidence. |
| **Black-box AI decisions** | You see each analyst's view, confidence and reasoning, the final verdict and why, and a full audit log for every run. |

You stay the decision-maker. The copilot does the homework, enforces the discipline, and remembers the outcomes.

---

## Architecture

```mermaid
flowchart LR
    A[Market Data<br/>prices + indicators] --> T[📉 Technical]
    A --> F[🏦 Fundamental]
    A --> N[📰 News]
    T --> S[🧠 Synthesis<br/>+ vector memory]
    F --> S
    N --> S
    S --> P[Portfolio<br/>positions & orders]
    P --> R{Risk gate}
    R -- fails --> X[No trade<br/>logged to memory]
    R -- passes --> D[Decision]
    D --> H{👤 Human approval}
    H -- reject --> X
    H -- approve --> E[Execution<br/>re-validate → bracket order]
    E --> M[(Weaviate memory<br/>P&L feedback)]
    X --> M
    M -.similar past setups.-> S
```

- **LangGraph** orchestrates the agents as a state graph. The three analysts run in parallel, and the human approval step uses LangGraph's `interrupt()`, with state checkpointed in SQLite so a run can pause and resume.
- **Groq** serves the LLM (`openai/gpt-oss-120b` by default) that powers the analyst and synthesis agents.
- **Alpaca** provides market data, news, account/positions, and paper order execution.
- **Financial Modeling Prep** provides fundamental ratios.
- **Weaviate** stores every decision with embeddings, enabling semantic search over past setups and their outcomes.

### Agents

| Agent | File | Role |
|---|---|---|
| Market Data | `agents/market_data_agent.py` | Fetches bars, computes RSI, MACD, Bollinger %B, ATR, volume ratio |
| Technical | `agents/technical_agent.py` | LLM reads indicators → bullish / bearish / neutral + confidence |
| Fundamental | `agents/fundamental_agent.py` | LLM interprets valuation & balance-sheet ratios |
| News | `agents/news_agent.py` | LLM scores sentiment of the latest headlines |
| Synthesis | `agents/synthesis_agent.py` | Combines the three views with similar past trades from memory |
| Portfolio | `agents/portfolio_agent.py` | Reads equity, current position and pending orders |
| Risk | `agents/risk_agent.py` | Confidence gate, exposure cap, position sizing, ATR stop/target |
| Decision | `agents/decision_agent.py` | Packages the proposed trade for review |
| Execution | `agents/execution_agent.py` | Price-drift check, exposure re-check, bracket order submission |

---

## Getting started

### 1. Prerequisites
- Python 3.11
- Free accounts / API keys for:
  - [Alpaca](https://alpaca.markets/) (paper trading keys)
  - [Groq](https://console.groq.com/)
  - [Financial Modeling Prep](https://site.financialmodelingprep.com/developer/docs)
  - [Weaviate Cloud](https://console.weaviate.cloud/) (a free sandbox cluster works; use an **Admin** API key)

### 2. Install
```bash
git clone https://github.com/seera-mukesh71/portfolio-copilot-langgraph.git
cd portfolio-copilot-langgraph
python -m venv venv
# Windows: venv\Scripts\activate    macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure
Copy `.env.example` to `.env` and fill in your keys:
```env
ALPACA_API_KEY=...
ALPACA_SECRET_KEY=...
ALPACA_BASE_URL=https://paper-api.alpaca.markets
GROQ_API_KEY=...
GROQ_MODEL=openai/gpt-oss-120b
FMP_API_KEY=...
WEAVIATE_URL=your-cluster.weaviate.cloud
WEAVIATE_API_KEY=...
```

### 4. Check everything is connected
```bash
python verify.py
```
All five checks (keys, Alpaca, FMP, Groq, Weaviate) should show ✅.

### 5. Run

**Dashboard (recommended):**
```bash
streamlit run dashboard.py
```
Pick symbols in the sidebar → **Run Copilot** → review any proposed trade → **Approve** or **Reject**. The *Portfolio* tab shows positions and open orders, and the *Memory* tab shows past decisions and realized P&L.

**Command line:**
```bash
python main.py
```
Runs the watchlist from `config.py` and asks `Approve this trade? (yes/no)` in the terminal.

---

## Configuration

Tune the strategy in `config.py`:

| Setting | Default | Meaning |
|---|---|---|
| `WATCHLIST` | `["AAPL", "MSFT", "TSLA"]` | Default symbols (you can add any ticker in the dashboard) |
| `MAX_POSITION_PCT` | `0.10` | Max 10% of equity in one symbol |
| `ATR_STOP_MULTIPLIER` | `1.5` | Stop loss distance = 1.5 × ATR |
| `ATR_PROFIT_MULTIPLIER` | `3.0` | Take profit distance = 3 × ATR (2:1 reward-to-risk) |
| `STOP_LOSS_PCT` / `TAKE_PROFIT_PCT` | `0.03` / `0.06` | Fallback levels if ATR is unavailable |
| `MAX_PRICE_DRIFT_PCT` | `0.02` | Abort if price moves more than 2% before execution |

The minimum confidence to trade (0.6) is set in `agents/risk_agent.py`.

## Deploying (Streamlit Community Cloud)

1. Push this repo to GitHub, then create an app at [share.streamlit.io](https://share.streamlit.io) with main file `dashboard.py` and Python 3.11.
2. In **Advanced settings → Secrets**, add the same keys as `.env` in TOML format (`KEY = "value"`, top level, no section headers).
3. **Make the app private** (Settings → Sharing). The dashboard has no login, and anyone with the link could approve trades on your account.
4. After changing secrets, use **Reboot app** so the new values are loaded.

## Project structure

```
├── agents/              # One file per agent node
├── graph.py             # LangGraph wiring, risk & approval gates, SQLite checkpointer
├── state.py             # Shared PortfolioState schema
├── alpaca_client.py     # Alpaca + FMP data and order helpers
├── memory.py            # Weaviate storage, similarity search, P&L reconciliation
├── dashboard.py         # Streamlit UI
├── main.py              # CLI runner
├── verify.py            # Connectivity health check
└── config.py            # Keys and strategy parameters
```

## Disclaimer

This project is for educational purposes. It trades with simulated money on Alpaca's paper environment. LLM outputs can be wrong. Past performance stored in memory does not guarantee future results. Do not connect it to a live brokerage account without fully understanding the risks.
