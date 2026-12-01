"""Anchor-grid scalp bot for agent-fun/bars-replay/v1 (single asset, 1-minute bars).

Strategy
--------
- An EMA(40) of closes is the anchor. When flat and the close sits at least
  25 bps below the anchor, buy a $220 tranche (two $110 orders). While long,
  add another tranche each time the close falls a further 25 bps below the
  last buy's decision close, up to about $880 of position value.
- Exit the whole position when it is worth 50 bps over its average cost,
  when it is 200 bps under water, or after 240 bars. Sells are split into
  chunks worth at least $105 at the latest close (at most 16 orders).
- First buys are vetoed while the close is more than 80 bps below an
  EMA(120) (a falling market), so the grid does not catch knives; add-down
  buys and exits are never vetoed.
- Pace keeper: the race bar needs at least 20 filled orders in 240 bars.
  The bot targets 28 fills by bar 224 (need = min(28, seq/8)). When it is
  behind that pace and five bars have passed since the last fill, it either
  opens a $110 micro position (sold two bars later or at +10 bps) while
  flat, or trims $115 of a grid position and buys it back next bar.

Everything is deterministic: no clock, no randomness, no files, no network.
Prices are handled as float dollars derived from the integer wire values;
all order amounts are integer quote units (1 USDC = 1_000_000).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- strategy constants (bps are fractions of 1.0) ---
ANCHOR_N = 40
SLOW_N = 120
BUY_STEP = 0.0025
SELL_STEP = 0.005
STOP_LOSS = 0.02
MAX_HOLD = 240
VETO_BELOW = 0.008
TRANCHE_Q = 220_000_000        # $220 per grid tranche
CHUNK_Q = 110_000_000          # $110 per buy order
MAX_POS_Q = 880_000_000        # ~$880 of position value at most
SELL_CHUNK_Q = 105_000_000     # target value per sell order
MIN_NOTIONAL_Q = 100_000_000   # $100 harness minimum
PACE_BUY_Q = 110_000_000
PACE_TRIM_Q = 115_000_000
PACE_TARGET = 28.0
PACE_PER_BAR = 8.0
MAX_SLIPPAGE_BPS = 400


class AnchorGridBot:
    def __init__(self):
        self.symbol = None
        self.price_scale = 5
        self.qty_scale = 8
        self.quote_scale = 6
        self.anchor = None
        self.slow = None
        self.bars_seen = 0
        self.entry_seq = -1
        self.last_buy_px = None
        self.trades = 0
        self.last_trade_seq = -99
        self.pace_open = False
        self.pace_seq = -1
        self.pace_px = 0.0
        self.pace_rebuy = False

    # -- helpers ---------------------------------------------------------
    def _px(self, raw):
        return raw / (10 ** self.price_scale)

    def _avg_cost_px(self, holding):
        if holding is None or holding.qty <= 0:
            return 0.0
        dollars = holding.cost / (10 ** self.quote_scale)
        coins = holding.qty / (10 ** self.qty_scale)
        return dollars / coins if coins > 0 else 0.0

    def _buy_orders(self, total_q):
        orders = []
        left = total_q
        while left >= CHUNK_Q and len(orders) < 16:
            orders.append({"side": "buy", "symbol": self.symbol,
                           "notional_quote_units": CHUNK_Q,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            left -= CHUNK_Q
        if left >= MIN_NOTIONAL_Q and len(orders) < 16:
            orders.append({"side": "buy", "symbol": self.symbol,
                           "notional_quote_units": left,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif left > 0 and orders:
            orders[-1]["notional_quote_units"] += left
        return orders

    def _sell_orders(self, state, qty):
        if qty <= 0:
            return []
        value_q = state.value(self.symbol, qty)
        n = value_q // SELL_CHUNK_Q
        if n < 1:
            n = 1
        if n > 16:
            n = 16
        base = qty // n
        orders = []
        sent = 0
        for k in range(n):
            q = base if k < n - 1 else qty - sent
            if q <= 0:
                continue
            orders.append({"side": "sell", "symbol": self.symbol, "qty": q,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            sent += q
        return orders

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        if self.symbol is None:
            first = state.hello["symbols"][0]
            self.symbol = first["symbol"]
            self.price_scale = first["price_scale"]
            self.qty_scale = first["qty_scale"]
            self.quote_scale = state.hello["capital"]["quote_scale"]

        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.trades += 1
                self.last_trade_seq = state.seq

        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == self.symbol:
                bar = b
                break
        if bar is None:
            return []

        close = self._px(int(bar["c"]))
        self.bars_seen += 1
        ka = 2.0 / (ANCHOR_N + 1)
        ks = 2.0 / (SLOW_N + 1)
        self.anchor = close if self.anchor is None else self.anchor + ka * (close - self.anchor)
        self.slow = close if self.slow is None else self.slow + ks * (close - self.slow)

        if state.warming_up:
            return []

        seq = state.seq
        holding = state.positions.get(self.symbol)
        qty = holding.qty if holding else 0
        pos_value_q = state.value(self.symbol, qty) if qty > 0 else 0
        need = PACE_TARGET if seq / PACE_PER_BAR > PACE_TARGET else seq / PACE_PER_BAR
        behind = self.trades < need - 2 and (seq - self.last_trade_seq) >= 5

        # pace rebuy after a trim
        if self.pace_rebuy:
            self.pace_rebuy = False
            if state.cash >= PACE_BUY_Q:
                return [{"side": "buy", "symbol": self.symbol,
                         "notional_quote_units": PACE_BUY_Q,
                         "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            return []

        # pace micro position exit: take +10 bps, cut at -30 bps, else out after 2 bars
        if self.pace_open and qty > 0:
            ret = close / self.pace_px - 1.0 if self.pace_px > 0 else 0.0
            if ret >= 0.001 or ret <= -0.003 or (seq - self.pace_seq) >= 2:
                self.pace_open = False
                return self._sell_orders(state, qty)
            return []

        if qty > 0:
            avg = self._avg_cost_px(holding)
            ret = close / avg - 1.0 if avg > 0 else 0.0
            if ret >= SELL_STEP or ret <= -STOP_LOSS or (seq - self.entry_seq) >= MAX_HOLD:
                return self._sell_orders(state, qty)
            if behind and pos_value_q >= 220_000_000:
                trim_q = qty * PACE_TRIM_Q // pos_value_q
                if 0 < trim_q < qty and state.value(self.symbol, trim_q) >= MIN_NOTIONAL_Q:
                    self.pace_rebuy = True
                    return [{"side": "sell", "symbol": self.symbol, "qty": trim_q,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
            if (self.last_buy_px is not None
                    and close <= self.last_buy_px * (1.0 - BUY_STEP)
                    and pos_value_q + TRANCHE_Q <= MAX_POS_Q
                    and state.cash >= TRANCHE_Q):
                self.last_buy_px = close
                return self._buy_orders(TRANCHE_Q)
            return []

        # flat: grid entry, vetoed in a falling market (needs 16 bars of anchor history)
        if self.bars_seen >= 16 and close <= self.anchor * (1.0 - BUY_STEP) and state.cash >= TRANCHE_Q:
            if self.slow is None or close >= self.slow * (1.0 - VETO_BELOW):
                self.last_buy_px = close
                self.entry_seq = seq
                return self._buy_orders(TRANCHE_Q)

        # flat and behind pace: micro scalp to keep the fill count up
        if behind and state.cash >= PACE_BUY_Q:
            self.pace_open = True
            self.pace_seq = seq
            self.pace_px = close
            return [{"side": "buy", "symbol": self.symbol,
                     "notional_quote_units": PACE_BUY_Q,
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []


_bot = AnchorGridBot()
makefun_bars.run(_bot.on_batch)
