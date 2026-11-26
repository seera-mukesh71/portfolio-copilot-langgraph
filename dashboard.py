# dashboard.py
import html
import re
import uuid

import pandas as pd
import streamlit as st
from langgraph.types import Command

from graph import build_graph
from config import (
    WATCHLIST,
    MAX_POSITION_PCT,
    ATR_STOP_MULTIPLIER,
    ATR_PROFIT_MULTIPLIER,
    MAX_PRICE_DRIFT_PCT,
)
from memory import store_decision, get_recent_decisions, reconcile_past_trades
from alpaca_client import (
    trading_client,
    get_account,
    get_positions,
    get_open_orders,
    cancel_order,
    cancel_all_orders,
)

MIN_CONFIDENCE = 0.6  # mirrors the gate in agents/risk_agent.py

st.set_page_config(page_title="Portfolio Copilot", page_icon="📈", layout="wide")

# ---------------------------------------------------------------------------
# Styling
# ---------------------------------------------------------------------------
GREEN, RED, GREY, AMBER, BLUE = "#22c55e", "#ef4444", "#94a3b8", "#f59e0b", "#38bdf8"
VIEW_COLORS = {"bullish": GREEN, "bearish": RED, "neutral": GREY}

st.markdown(
    """
<style>
  /* leave room for Streamlit's fixed top toolbar so the title isn't clipped */
  .block-container {padding-top: 4.5rem; padding-bottom: 3rem; max-width: 1400px;}
  footer {visibility: hidden;}
  h1, h2, h3 {letter-spacing: -0.01em;}

  /* fixed-width sidebar: hide the drag-to-resize handle (collapse button still works) */
  section[data-testid="stSidebar"][aria-expanded="true"] {
    width: 300px !important; min-width: 300px !important; max-width: 300px !important;
  }
  section[data-testid="stSidebar"] div[style*="col-resize"] {display: none !important; pointer-events: none !important;}

  .hero {display:flex; justify-content:space-between; align-items:flex-end; gap:1rem;
         flex-wrap:wrap; margin-bottom: 1.2rem;}
  .hero h1 {font-size: 2rem; line-height: 1.25; margin: 0; padding: 0; font-weight: 700;}
  .hero p {color: #94a3b8; margin: .25rem 0 0 0; font-size: .95rem;}

  .pill {display:inline-flex; align-items:center; gap:.35rem; padding: .18rem .65rem;
         border-radius: 999px; font-size: .75rem; font-weight: 600; letter-spacing:.02em;
         color: var(--c); background: color-mix(in srgb, var(--c) 14%, transparent);
         border: 1px solid color-mix(in srgb, var(--c) 40%, transparent); white-space:nowrap;}
  .dot {width:.45rem; height:.45rem; border-radius:50%; background: var(--c);}

  .kpi {background:#131c2e; border:1px solid #1e293b; border-radius:14px; padding: .9rem 1rem;
        height: 100%; min-width: 0;}
  .kpi .label {color:#94a3b8; font-size:.75rem; text-transform:uppercase; letter-spacing:.06em;
               white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
  /* numbers always stay on one line and shrink with the card width */
  .kpi .value {font-size: clamp(1rem, 1.45vw, 1.5rem); line-height:1.3; font-weight:700; margin-top:.3rem;
               font-variant-numeric: tabular-nums; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
  .kpi .sub {font-size:.78rem; margin-top:.2rem; color:#94a3b8;
             white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}

  .agent {background:#0f172a; border:1px solid #1e293b; border-radius:12px; padding:.9rem 1rem; height:100%;}
  .agent .head {display:flex; justify-content:space-between; align-items:center; margin-bottom:.55rem;}
  .agent .name {font-weight:600; font-size:.9rem;}
  .agent .summary {color:#cbd5e1; font-size:.85rem; line-height:1.45; margin-top:.55rem;}
  .bar {height:6px; border-radius:999px; background:#1e293b; overflow:hidden;}
  .bar > div {height:100%; border-radius:999px;}
  .barlabel {display:flex; justify-content:space-between; color:#94a3b8; font-size:.72rem; margin-bottom:.25rem;}

  .callout {border-left: 3px solid var(--c); background: color-mix(in srgb, var(--c) 8%, #0f172a);
            border-radius: 0 10px 10px 0; padding:.75rem 1rem; font-size:.9rem; line-height:1.5; color:#e2e8f0;}
  .callout b {color: var(--c);}

  .metrics {display:flex; gap:1.6rem; flex-wrap:wrap; color:#94a3b8; font-size:.8rem;}
  .metrics span b {color:#e2e8f0; font-weight:600; font-variant-numeric: tabular-nums;}

  .levels {display:grid; grid-template-columns: repeat(6, minmax(0,1fr)); gap:.6rem;}
  .level {background:#0f172a; border:1px solid #1e293b; border-radius:10px; padding:.6rem .8rem;}
  .level .l {color:#94a3b8; font-size:.72rem; text-transform:uppercase; letter-spacing:.05em;}
  .level .v {font-size:1.1rem; font-weight:700; font-variant-numeric: tabular-nums;}
  .level .s {font-size:.75rem;}
  @media (max-width: 900px) {.levels {grid-template-columns: repeat(2, minmax(0,1fr));}}

  .symhead {display:flex; align-items:center; gap:.7rem; flex-wrap:wrap;}
  .symhead .sym {font-size:1.35rem; font-weight:700;}
  .muted {color:#94a3b8; font-size:.85rem;}

  .step {display:flex; gap:.6rem; margin:.35rem 0; font-size:.85rem; color:#cbd5e1;}
  .step .n {flex:0 0 1.35rem; height:1.35rem; border-radius:50%; background:#1e293b; color:#10b981;
            font-size:.72rem; font-weight:700; display:flex; align-items:center; justify-content:center;}
  .empty {text-align:center; padding: 3rem 1rem; border:1px dashed #1e293b; border-radius:14px; color:#94a3b8;}
  .empty .big {font-size:2.2rem;}
</style>
""",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Small rendering helpers
# ---------------------------------------------------------------------------
def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def to_float(x, default=0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def pill(text, color, dot=False) -> str:
    d = '<span class="dot"></span>' if dot else ""
    return f'<span class="pill" style="--c:{color}">{d}{esc(text)}</span>'


def view_pill(view) -> str:
    view = (view or "neutral").lower()
    arrow = {"bullish": "▲", "bearish": "▼"}.get(view, "●")
    return pill(f"{arrow} {view.upper()}", VIEW_COLORS.get(view, GREY))


def conf_bar(conf, color, label="Confidence") -> str:
    pct = max(0.0, min(1.0, to_float(conf))) * 100
    return (
        f'<div class="barlabel"><span>{label}</span><span>{pct:.0f}%</span></div>'
        f'<div class="bar"><div style="width:{pct:.0f}%; background:{color}"></div></div>'
    )


def money(x, signed=False) -> str:
    v = to_float(x)
    s = f"${abs(v):,.2f}"
    if signed:
        return ("+" if v >= 0 else "−") + s
    return ("−" if v < 0 else "") + s


def kpi(label, value, sub="", color=None) -> str:
    style = f' style="color:{color}"' if color else ""
    return (
        f'<div class="kpi"><div class="label">{esc(label)}</div>'
        f'<div class="value"{style}>{value}</div><div class="sub">{sub}</div></div>'
    )


def agent_card(icon, name, analysis: dict) -> str:
    analysis = analysis or {}
    view = (analysis.get("view") or "neutral").lower()
    color = VIEW_COLORS.get(view, GREY)
    summary = analysis.get("summary") or analysis.get("rationale") or "No summary returned."
    return (
        f'<div class="agent"><div class="head"><span class="name">{icon} {esc(name)}</span>'
        f"{view_pill(view)}</div>{conf_bar(analysis.get('confidence'), color)}"
        f'<div class="summary">{esc(summary)}</div></div>'
    )


def render_agent_row(state: dict):
    cols = st.columns(3)
    specs = [
        ("📉", "Technical", state.get("technical_analysis")),
        ("🏦", "Fundamental", state.get("fundamental_analysis")),
        ("📰", "News", state.get("news_analysis")),
    ]
    for col, (icon, name, data) in zip(cols, specs):
        col.markdown(agent_card(icon, name, data), unsafe_allow_html=True)


def render_market_strip(state: dict):
    md = state.get("market_data") or {}
    ti = state.get("technical_indicators") or {}
    if not md and not ti:
        return
    rsi = to_float(ti.get("rsi_14"), None) if ti.get("rsi_14") is not None else None
    rsi_note = ""
    if rsi is not None:
        rsi_note = " (overbought)" if rsi >= 70 else " (oversold)" if rsi <= 30 else ""
    parts = [
        ("Last close", money(md.get("last_close")) if md.get("last_close") else "—"),
        ("vs 30d avg", f"{to_float(md.get('pct_vs_30d_avg')):+.2f}%" if md else "—"),
        ("RSI 14", f"{rsi:.1f}{rsi_note}" if rsi is not None else "—"),
        ("MACD hist", f"{to_float(ti.get('macd_histogram')):+.3f}" if ti else "—"),
        ("ATR", f"{money(ti.get('atr'))} ({to_float(ti.get('atr_pct')):.2f}%)" if ti.get("atr") else "—"),
        ("Volume vs 30d", f"{to_float(ti.get('volume_ratio')):.2f}×" if ti else "—"),
    ]
    st.markdown(
        '<div class="metrics">' + "".join(f"<span>{k} <b>{esc(v)}</b></span>" for k, v in parts) + "</div>",
        unsafe_allow_html=True,
    )


def outcome_of(result: dict):
    """Returns (label, color, detail) describing how a run ended."""
    if "error" in result:
        return "Run failed", RED, result["error"]
    ex = result.get("execution_result") or {}
    status = ex.get("status")
    if status == "submitted":
        return "Order submitted", GREEN, f"{ex.get('side', '').upper()} {ex.get('qty')} @ ~{money(ex.get('entry_price'))}"
    if status == "aborted":
        return "Aborted at execution", AMBER, str(ex.get("reason") or ex.get("error") or "")
    if status == "error":
        return "Order error", RED, str(ex.get("error", ""))
    if result.get("approval_status") == "rejected":
        return "Rejected by you", GREY, "You declined the proposed trade."
    risk = result.get("risk_check") or {}
    if risk and not risk.get("passed", True):
        return "Blocked by risk rules", AMBER, "; ".join(risk.get("reasons") or [])
    return "No trade", GREY, ""


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
ss = st.session_state
if "graph" not in ss:
    ss.graph = build_graph()
ss.setdefault("pending", {})   # symbol -> {"config":..., "interrupt_data":..., "state":...}
ss.setdefault("results", {})   # symbol -> final graph state
ss.setdefault("watchlist", list(WATCHLIST))
ss.setdefault("flash", [])     # messages to show after a rerun
ss.setdefault("memory_view", None)
graph = ss.graph


def flash(kind, msg):
    ss.flash.append((kind, msg))


def resolve_pending(symbol: str, decision: str):
    entry = ss.pending[symbol]
    try:
        final_result = graph.invoke(Command(resume=decision), config=entry["config"])
    except Exception as e:
        flash("error", f"{symbol}: could not {decision[:-1]} the trade: {e}")
        return
    ss.results[symbol] = final_result
    del ss.pending[symbol]
    try:
        store_decision(final_result)
    except Exception as e:
        flash("warning", f"Could not store memory for {symbol}: {e}")
    if decision == "approved":
        label, _, detail = outcome_of(final_result)
        flash("success" if label == "Order submitted" else "warning", f"{symbol}: {label}. {detail}")
    else:
        flash("info", f"{symbol}: trade rejected and recorded to memory.")


# ---------------------------------------------------------------------------
# Sidebar: controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## 📈 Portfolio Copilot")
    st.markdown(pill("PAPER TRADING", AMBER, dot=True), unsafe_allow_html=True)
    st.write("")

    selected_symbols = st.multiselect(
        "Watchlist to analyze",
        options=ss.watchlist,
        default=ss.watchlist,
    )

    with st.form("add_ticker", clear_on_submit=True, border=False):
        c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
        new_sym = c1.text_input("Add a ticker", placeholder="e.g. NVDA").strip().upper()
        added = c2.form_submit_button("Add", width="stretch")
    if added and new_sym:
        if not re.fullmatch(r"[A-Z][A-Z.]{0,5}", new_sym):
            st.error(f"'{new_sym}' doesn't look like a ticker.")
        elif new_sym not in ss.watchlist:
            ss.watchlist.append(new_sym)
            st.rerun()

    run_clicked = st.button(
        "▶  Run Copilot", type="primary", width="stretch", disabled=not selected_symbols
    )
    sync_clicked = st.button("🔄  Sync P&L from Alpaca", width="stretch")

    st.divider()
    st.markdown("**Risk guardrails**")
    st.markdown(
        f"""
<div class="metrics" style="flex-direction:column; gap:.3rem">
  <span>Min confidence to trade <b>{MIN_CONFIDENCE:.0%}</b></span>
  <span>Max position per symbol <b>{MAX_POSITION_PCT:.0%} of equity</b></span>
  <span>Stop loss <b>{ATR_STOP_MULTIPLIER}× ATR</b> · Target <b>{ATR_PROFIT_MULTIPLIER}× ATR</b></span>
  <span>Max price drift before re-check <b>{MAX_PRICE_DRIFT_PCT:.0%}</b></span>
</div>""",
        unsafe_allow_html=True,
    )

    with st.expander("How it works"):
        steps = [
            "Pull 60 days of prices and compute RSI, MACD, Bollinger, ATR.",
            "Three AI analysts — technical, fundamental, news — form independent views in parallel.",
            "A senior agent weighs them, plus similar past trades from memory.",
            "Risk rules size the position and set ATR-based stop & target.",
            "You approve or reject. Nothing is traded without you.",
            "Fills are reconciled and outcomes feed back into memory.",
        ]
        st.markdown(
            "".join(f'<div class="step"><span class="n">{i}</span><span>{esc(s)}</span></div>'
                    for i, s in enumerate(steps, 1)),
            unsafe_allow_html=True,
        )

# ---------------------------------------------------------------------------
# Header + market clock
# ---------------------------------------------------------------------------
try:
    clock = trading_client.get_clock()
    if clock.is_open:
        market = pill("MARKET OPEN", GREEN, dot=True)
    else:
        market = pill(f"MARKET CLOSED · opens {clock.next_open.strftime('%a %b %d, %I:%M %p ET')}", GREY, dot=True)
except Exception:
    market = ""

st.markdown(
    f"""
<div class="hero">
  <div>
    <h1>Portfolio Copilot</h1>
    <p>Multi-agent research, disciplined risk sizing, and you in control of every trade.</p>
  </div>
  <div>{market}</div>
</div>""",
    unsafe_allow_html=True,
)

for kind, msg in ss.flash:
    getattr(st, kind)(msg)
ss.flash = []

# ---------------------------------------------------------------------------
# Account KPIs
# ---------------------------------------------------------------------------
try:
    account = get_account()
    positions = get_positions()
    equity = to_float(account.equity)
    last_equity = to_float(getattr(account, "last_equity", None), equity)
    day_change = equity - last_equity
    day_pct = (day_change / last_equity * 100) if last_equity else 0.0
    open_pl = sum(to_float(p.unrealized_pl) for p in positions)
    gross = sum(abs(to_float(p.market_value)) for p in positions)

    k = st.columns(5)
    k[0].markdown(kpi("Equity", money(equity), f"{money(day_change, signed=True)} ({day_pct:+.2f}%) today",
                      None), unsafe_allow_html=True)
    k[1].markdown(kpi("Cash", money(account.cash), f"{(to_float(account.cash) / equity * 100) if equity else 0:.0f}% of equity"), unsafe_allow_html=True)
    k[2].markdown(kpi("Buying power", money(account.buying_power), "incl. margin"), unsafe_allow_html=True)
    k[3].markdown(kpi("Open P/L", money(open_pl, signed=True), f"across {len(positions)} position(s)",
                      GREEN if open_pl >= 0 else RED), unsafe_allow_html=True)
    k[4].markdown(kpi("Invested", f"{(gross / equity * 100) if equity else 0:.1f}%", f"{money(gross)} in positions"),
                  unsafe_allow_html=True)
except Exception as e:
    account, positions, equity = None, [], 0.0
    st.error(f"Could not load account info: {e}")

st.write("")

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
if sync_clicked:
    with st.spinner("Reconciling filled orders with memory..."):
        try:
            reconcile_past_trades()
            st.success("P&L synced — closed trades in memory now carry their realized outcome.")
        except Exception as e:
            st.error(f"Reconciliation error: {e}")

if run_clicked:
    with st.status(f"Running copilot on {len(selected_symbols)} symbol(s)…", expanded=True) as status:
        status.write("Reconciling past trades with Alpaca fills…")
        try:
            reconcile_past_trades()
        except Exception as e:
            status.write(f"⚠️ Reconciliation note: {e}")

        proposed = 0
        for symbol in selected_symbols:
            status.write(f"Analyzing **{symbol}** — market data → 3 analysts → synthesis → risk…")
            config = {"configurable": {"thread_id": str(uuid.uuid4())}}
            ss.pending.pop(symbol, None)
            try:
                result = graph.invoke({"symbol": symbol, "log": []}, config=config)
            except Exception as e:
                ss.results[symbol] = {"error": str(e)}
                status.write(f"❌ {symbol} failed: {e}")
                continue

            if "__interrupt__" in result:
                ss.pending[symbol] = {
                    "config": config,
                    "interrupt_data": result["__interrupt__"][0].value,
                    "state": {k: v for k, v in result.items() if k != "__interrupt__"},
                }
                ss.results.pop(symbol, None)
                proposed += 1
            else:
                ss.results[symbol] = result
                try:
                    store_decision(result)
                except Exception as e:
                    status.write(f"⚠️ Could not store memory for {symbol}: {e}")

        status.update(
            label=f"Done — {proposed} trade(s) awaiting your approval" if proposed else "Done — no trades proposed",
            state="complete",
            expanded=False,
        )

# ---------------------------------------------------------------------------
# Pending approvals (always on top — this is the decision point)
# ---------------------------------------------------------------------------
if ss.pending:
    st.markdown(f"### 🔔 Awaiting your approval &nbsp;{pill(str(len(ss.pending)), AMBER)}", unsafe_allow_html=True)
    st.caption("The copilot found a trade that passed every risk rule. Review the reasoning, then decide.")

    for symbol in list(ss.pending.keys()):
        entry = ss.pending[symbol]
        trade = entry["interrupt_data"]["proposed_trade"]
        state = entry.get("state", {})
        side = trade.get("side", "").lower()
        side_color = GREEN if side == "buy" else RED
        qty = to_float(trade.get("qty"))
        entry_px = to_float(trade.get("entry_price"))
        stop_px = to_float(trade.get("stop_loss_price"))
        tgt_px = to_float(trade.get("take_profit_price"))
        risk_ps = abs(entry_px - stop_px)
        reward_ps = abs(tgt_px - entry_px)
        rr = reward_ps / risk_ps if risk_ps else 0
        notional = qty * entry_px
        pct_eq = (notional / equity * 100) if equity else 0
        conf = to_float(trade.get("confidence"))

        with st.container(border=True):
            st.markdown(
                f'<div class="symhead"><span class="sym">{esc(symbol)}</span>'
                f'{pill(side.upper() + " " + f"{qty:g} shares", side_color)}'
                f'{pill(f"{conf:.0%} confidence", BLUE)}</div>',
                unsafe_allow_html=True,
            )
            st.write("")
            st.markdown(
                f"""
<div class="levels">
  <div class="level"><div class="l">Entry</div><div class="v">{money(entry_px)}</div><div class="s muted">live price</div></div>
  <div class="level"><div class="l">Stop loss</div><div class="v" style="color:{RED}">{money(stop_px)}</div>
       <div class="s" style="color:{RED}">{(stop_px - entry_px) / entry_px * 100 if entry_px else 0:+.2f}%</div></div>
  <div class="level"><div class="l">Take profit</div><div class="v" style="color:{GREEN}">{money(tgt_px)}</div>
       <div class="s" style="color:{GREEN}">{(tgt_px - entry_px) / entry_px * 100 if entry_px else 0:+.2f}%</div></div>
  <div class="level"><div class="l">Reward : risk</div><div class="v">{rr:.1f} : 1</div><div class="s muted">target vs stop</div></div>
  <div class="level"><div class="l">Max loss</div><div class="v">{money(qty * risk_ps)}</div><div class="s muted">if stop is hit</div></div>
  <div class="level"><div class="l">Position size</div><div class="v">{money(notional)}</div><div class="s muted">{pct_eq:.1f}% of equity</div></div>
</div>""",
                unsafe_allow_html=True,
            )
            st.write("")
            if state:
                render_agent_row(state)
                st.write("")
            st.markdown(
                f'<div class="callout" style="--c:{BLUE}"><b>Why this trade:</b> {esc(trade.get("rationale"))}</div>',
                unsafe_allow_html=True,
            )
            st.write("")
            b1, b2, _ = st.columns([1, 1, 3])
            if b1.button(f"✅ Approve {symbol}", key=f"approve_{symbol}", type="primary", width="stretch"):
                with st.spinner("Re-checking price & exposure, then submitting bracket order…"):
                    resolve_pending(symbol, "approved")
                st.rerun()
            if b2.button(f"✕ Reject {symbol}", key=f"reject_{symbol}", width="stretch"):
                resolve_pending(symbol, "rejected")
                st.rerun()
    st.write("")

# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------
tab_signals, tab_portfolio, tab_memory = st.tabs(["📡  Signals", "💼  Portfolio", "🧠  Memory"])

# --- Signals --------------------------------------------------------------
with tab_signals:
    if not ss.results:
        st.markdown(
            """
<div class="empty"><div class="big">📡</div>
<p><b>No analysis yet.</b><br>Pick symbols in the sidebar and press <b>Run Copilot</b>.
Each symbol gets a technical, fundamental and news read, a combined verdict, and a risk check.</p></div>""",
            unsafe_allow_html=True,
        )
    for symbol, result in ss.results.items():
        label, color, detail = outcome_of(result)
        analysis = result.get("analysis") or {}
        with st.container(border=True):
            head_l, head_r = st.columns([3, 2], vertical_alignment="center")
            final = (
                view_pill(analysis.get("view")) + "&nbsp;" + pill(f"{to_float(analysis.get('confidence')):.0%} confidence", BLUE)
                if analysis else ""
            )
            head_l.markdown(
                f'<div class="symhead"><span class="sym">{esc(symbol)}</span>{final}</div>',
                unsafe_allow_html=True,
            )
            head_r.markdown(
                f'<div style="text-align:right">{pill(label, color, dot=True)}</div>', unsafe_allow_html=True
            )

            if "error" in result:
                st.error(result["error"])
                continue

            render_market_strip(result)
            st.write("")
            render_agent_row(result)
            st.write("")

            if analysis.get("rationale"):
                st.markdown(
                    f'<div class="callout" style="--c:{VIEW_COLORS.get((analysis.get("view") or "").lower(), GREY)}">'
                    f'<b>Verdict:</b> {esc(analysis["rationale"])}</div>',
                    unsafe_allow_html=True,
                )
                st.write("")
            if detail:
                st.markdown(
                    f'<div class="callout" style="--c:{color}"><b>{esc(label)}:</b> {esc(detail)}</div>',
                    unsafe_allow_html=True,
                )

            with st.expander("Agent log trail"):
                st.code("\n".join(result.get("log", [])) or "—", language=None, wrap_lines=True)
                if result.get("execution_result"):
                    st.json(result["execution_result"])

# --- Portfolio ------------------------------------------------------------
with tab_portfolio:
    st.markdown("#### Positions")
    if positions:
        df = pd.DataFrame(
            [
                {
                    "Symbol": p.symbol,
                    "Side": str(getattr(p.side, "value", p.side)).upper(),
                    "Qty": to_float(p.qty),
                    "Avg entry": to_float(p.avg_entry_price),
                    "Price": to_float(p.current_price),
                    "Market value": to_float(p.market_value),
                    "Unrealized P/L": to_float(p.unrealized_pl),
                    "P/L %": to_float(p.unrealized_plpc) * 100,
                }
                for p in positions
            ]
        )

        def _pl_color(v):
            return f"color: {GREEN if v >= 0 else RED}; font-weight: 600"

        styled = (
            df.style.format(
                {
                    "Qty": "{:g}",
                    "Avg entry": "${:,.2f}",
                    "Price": "${:,.2f}",
                    "Market value": "${:,.2f}",
                    "Unrealized P/L": "{:+,.2f}",
                    "P/L %": "{:+.2f}%",
                }
            ).map(_pl_color, subset=["Unrealized P/L", "P/L %"])
        )
        st.dataframe(styled, hide_index=True, width="stretch")
    else:
        st.info("No open positions.")

    st.write("")
    st.markdown("#### Open orders")
    try:
        open_orders = get_open_orders()
    except Exception as e:
        open_orders = []
        st.error(f"Could not load open orders: {e}")

    if open_orders:
        for order in open_orders:
            side = order.side.value.lower()
            with st.container(border=True):
                c1, c2, c3, c4, c5 = st.columns([1.2, 1, 1.4, 2, 1], vertical_alignment="center")
                c1.markdown(f"**{order.symbol}**")
                c2.markdown(pill(side.upper(), GREEN if side == "buy" else RED), unsafe_allow_html=True)
                order_kind = getattr(order.order_class, "value", "") or getattr(order.type, "value", "")
                c3.markdown(f"{to_float(order.qty):g} sh · <span class='muted'>{esc(order_kind)}</span>",
                            unsafe_allow_html=True)
                c4.markdown(f"<span class='muted'>Submitted {order.submitted_at.strftime('%b %d, %I:%M %p')} UTC · "
                            f"{esc(getattr(order.status, 'value', order.status))}</span>", unsafe_allow_html=True)
                if c5.button("Cancel", key=f"cancel_{order.id}", width="stretch"):
                    try:
                        cancel_order(str(order.id))
                        flash("success", f"Cancelled {order.symbol} order.")
                    except Exception as e:
                        flash("error", f"Could not cancel order: {e}")
                    st.rerun()
        if st.button("Cancel all open orders"):
            try:
                cancel_all_orders()
                flash("success", "All open orders cancelled.")
            except Exception as e:
                flash("error", f"Could not cancel all orders: {e}")
            st.rerun()
    else:
        st.info("No open orders.")

# --- Memory ---------------------------------------------------------------
with tab_memory:
    st.caption(
        "Every run is stored in Weaviate. When orders fill and close, the realized P&L is written back, "
        "and the synthesis agent retrieves similar past setups before making new calls."
    )
    m1, m2 = st.columns([2, 1], vertical_alignment="bottom")
    mem_symbol = m1.selectbox("Symbol", options=ss.watchlist)
    if m2.button("Load history", width="stretch"):
        try:
            ss.memory_view = (mem_symbol, get_recent_decisions(mem_symbol, limit=25))
        except Exception as e:
            ss.memory_view = None
            st.error(f"Could not load memory: {e}")

    if ss.memory_view and ss.memory_view[0] == mem_symbol:
        decisions = ss.memory_view[1]
        if not decisions:
            st.info(f"No past decisions stored yet for {mem_symbol}.")
        else:
            mdf = pd.DataFrame(decisions)
            closed = mdf[mdf["outcome"].astype(str).str.contains("take_profit|stopped_out|closed_", na=False)]
            pnl = pd.to_numeric(closed.get("pnl_pct"), errors="coerce").dropna() if not closed.empty else pd.Series(dtype=float)
            s = st.columns(4)
            s[0].markdown(kpi("Decisions", len(mdf)), unsafe_allow_html=True)
            s[1].markdown(kpi("Orders sent", int((mdf["execution_status"] == "submitted").sum())), unsafe_allow_html=True)
            s[2].markdown(kpi("Closed trades", len(pnl), f"{int((pnl > 0).sum())} win · {int((pnl < 0).sum())} loss"),
                          unsafe_allow_html=True)
            s[3].markdown(
                kpi("Avg realized", f"{pnl.mean():+.2f}%" if len(pnl) else "—", "per closed trade",
                    (GREEN if pnl.mean() >= 0 else RED) if len(pnl) else None),
                unsafe_allow_html=True,
            )
            st.write("")
            if "timestamp" in mdf:
                mdf = mdf.sort_values("timestamp", ascending=False, na_position="last")
            st.dataframe(
                mdf[["timestamp", "view", "confidence", "side", "approval_status", "execution_status",
                     "outcome", "pnl_pct", "rationale"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "timestamp": st.column_config.TextColumn("When"),
                    "view": "View",
                    "confidence": st.column_config.ProgressColumn("Confidence", min_value=0, max_value=1, format="%.2f"),
                    "side": "Side",
                    "approval_status": "Approval",
                    "execution_status": "Execution",
                    "outcome": "Outcome",
                    "pnl_pct": st.column_config.NumberColumn("P&L %", format="%+.2f%%"),
                    "rationale": st.column_config.TextColumn("Rationale", width="large"),
                },
            )
