"""Kestrel Options Steady - defined-risk premium seller, MPPM(gamma=10).

Edge: Deribit BTC/ETH implied vol (~59-62%) sits well above recent
realised vol (~35-45% annualised, 1-3 day), a variance-risk premium
that short-dated options pay to sellers. Long options bleed theta
plus spread; naked shorts risk liquidation. This bot sells defined-
risk iron condors only: short strikes ~7% below / 9% above spot
(uptrend skew), wings a further ~6% out, expiry 2-9 days, on BTC
and ETH (Deribit USDC, trades 24/7, European cash settlement).
Max loss per structure is budgeted (~1.2% equity BTC, ~0.8% ETH,
correlated breach capped near 2%); wings are bought before shorts
are sold so the position is never naked. Management: take profit
when buy-back cost falls to 35% of entry credit, stop when cost
reaches 2.2x credit or spot crosses a short strike, hold to expiry
when safely inside (settlement pays no fee), flatten before the
deadline. Parameter choice from a Monte Carlo grid (strike distance
6-12%, width 4-6%, realised-vol scenarios 35/45/60%, bid/ask haircut
and Deribit fees): 8% distance / 6% width was the robust middle.
Every order tagged mf1.<commit8>.<n>, counter persisted pre-send.
Env: CT_API_KEY, RACE_COMMIT8, STATE_PATH. No keys in repo.
"""
import json, math, os, subprocess, sys, time
from datetime import datetime, timezone

API = "https://api.predicted.gg"
KEY = os.environ["CT_API_KEY"]
COMMIT8 = os.environ["RACE_COMMIT8"]
STATE_PATH = os.environ.get("STATE_PATH", "/tmp/opt-state.json")
DEADLINE = datetime(2027, 1, 4, 21, 30, tzinfo=timezone.utc)
# Risk budgets are max-loss dollars per structure, not notional:
# BTC $1,200 + ETH $800 caps a correlated breach near 2% of equity.
UNDERLYINGS = {
    "BTC": {"pred": "BTC-USD", "kraken": "XBTUSD", "index": "btc_usd",
            "risk": 1200.0, "step": 0.01, "cap": 0.8, "dec": 2},
    "ETH": {"pred": "ETH-USD", "kraken": "ETHUSD", "index": "eth_usd",
            "risk": 800.0, "step": 0.1, "cap": 20.0, "dec": 1},
}

def log(*a):
    print(datetime.now(timezone.utc).strftime("%FT%TZ"), *a, flush=True)

def curl_json(url, method="GET", payload=None, auth=False, timeout=30):
    cmd = ["curl", "-s", "--max-time", str(timeout), "-X", method,
           "-H", "User-Agent: Mozilla/5.0"]
    if auth:
        cmd += ["-H", "Authorization: Bearer " + KEY]
    if payload is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(payload)]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 10)
    return json.loads(out.stdout)

def api(path, payload=None):
    return curl_json(API + path, "POST" if payload is not None else "GET",
                     payload, auth=True)

def load_state():
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"counter": 0, "peak": 100000.0, "day": "", "day_open": 100000.0,
                "halt_until": 0, "structures": {}, "done_expiries": []}

def save_state(st):
    tmp = STATE_PATH + ".tmp"
    json.dump(st, open(tmp, "w")); os.replace(tmp, STATE_PATH)

def deribit_chain():
    d = curl_json("https://www.deribit.com/api/v2/public/"
                  "get_book_summary_by_currency?currency=USDC&kind=option")
    return {r["instrument_name"]: r for r in d.get("result", [])}

def spot_and_rv(cfg):
    d = curl_json("https://www.deribit.com/api/v2/public/get_index_price"
                  f"?index_name={cfg['index']}")
    spot = float(d["result"]["index_price"])
    k = curl_json(f"https://api.kraken.com/0/public/OHLC?pair={cfg['kraken']}&interval=60")
    rows = list(k["result"].values())[0]
    closes = [float(r[4]) for r in rows][-73:]
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    rv = (sum(r * r for r in rets) / len(rets)) ** 0.5 * math.sqrt(24 * 365)
    return spot, rv

def parse_name(name):
    # BTC_USDC-1JAN27-46000-P
    try:
        parts = name.split("-")
        exp = datetime.strptime(parts[1], "%d%b%y").replace(
            hour=8, tzinfo=timezone.utc)
        strike = float(parts[2].replace("d", "."))
        return exp, strike, parts[3]
    except Exception:
        return None

def positions():
    d = api("/v1/positions")
    items = d.get("items", d if isinstance(d, list) else [])
    return {p["symbol"]: p for p in items if float(p.get("qty", 0)) != 0}

def place(st, symbol, side, qty, dec):
    st["counter"] += 1; save_state(st)  # counter before send: no reuse
    payload = {"client_order_id": f"mf1.{COMMIT8}.{st['counter']}",
               "symbol": symbol, "asset_class": "option", "side": side,
               "type": "market", "qty": f"{qty:.{dec}f}",
               "time_in_force": "gtc"}
    try:
        r = api("/v1/orders", payload)
        o = r.get("order", r)
        log("order", payload["client_order_id"], symbol, side, payload["qty"],
            o.get("status"), "filled", o.get("filled_qty"))
        return o.get("status") in ("filled", "partially_filled", "accepted", "open")
    except Exception as e:
        log("order refused", symbol, side, str(e)[:140])
        return False

def tradable_symbols(pred_underlying):
    out = set()
    cursor = None
    for _ in range(6):
        path = (f"/v1/instruments?underlying={pred_underlying}"
                f"&asset_class=option&limit=500")
        if cursor:
            path += f"&cursor={cursor}"
        d = api(path)
        for i in d.get("items", []):
            if i.get("tradable"):
                out.add(i["symbol"])
        cursor = d.get("next_cursor")
        if not d.get("has_more") or not cursor:
            break
    return out

def clean_strikes(chain, prefix, exp_label, typ):
    out = []
    for name, q in chain.items():
        if not name.startswith(f"{prefix}_USDC-{exp_label}-"):
            continue
        parsed = parse_name(name)
        if not parsed or parsed[2] != typ:
            continue
        bid, ask = q.get("bid_price"), q.get("ask_price")
        if not bid or not ask or ask <= bid:
            continue
        if (ask - bid) / ((bid + ask) / 2) > 0.099:
            continue  # predicted refuses spread over 10% of mid
        out.append({"symbol": name, "strike": parsed[1], "type": typ,
                    "bid": bid, "ask": ask, "iv": q.get("mark_iv") or 0})
    return sorted(out, key=lambda x: x["strike"])

def pick_spread(chain, prefix, exp_label, typ, spot):
    """Best clean credit spread: short 3.5-10% OTM, wing 1.5-7% beyond,
    maximising credit/width discounted for close short strikes."""
    strikes = clean_strikes(chain, prefix, exp_label, typ)
    best = None
    for short in strikes:
        dist = (spot - short["strike"]) / spot if typ == "P" else (short["strike"] - spot) / spot
        if not (0.035 <= dist <= 0.10):
            continue
        for wing in strikes:
            width = (short["strike"] - wing["strike"]) if typ == "P" else (wing["strike"] - short["strike"])
            if not (0.015 * spot <= width <= 0.07 * spot):
                continue
            credit = short["bid"] - wing["ask"]
            if credit <= 0:
                continue
            ratio = credit / width
            if ratio < 0.10:
                continue
            score = ratio * min(1.0, dist / 0.06)
            if best is None or score > best[0]:
                best = (score, short, wing, credit, width, dist)
    if not best:
        return None
    _score, short, wing, credit, width, dist = best
    return short, wing, credit, width, dist

def close_structure(st, key, struct, chain):
    cfg = UNDERLYINGS[struct["underlying"]]
    ok = True
    # buy back shorts first, then sell wings
    for leg in sorted(struct["legs"], key=lambda x: 0 if x["side"] == "sell" else 1):
        side = "buy" if leg["side"] == "sell" else "sell"
        if not place(st, leg["symbol"], side, struct["qty"], cfg["dec"]):
            ok = False
        time.sleep(2)
    log("closed", key, "ok", ok)
    st["structures"].pop(key, None)
    if struct["expiry"] not in st["done_expiries"]:
        st["done_expiries"].append(struct["expiry"])
    save_state(st)
    return ok

def open_structure(st, und, cfg, chain, now):
    spot, rv = spot_and_rv(cfg)
    # candidate expiries 2-9 days out, nearest first
    exps = {}
    for name in chain:
        if not name.startswith(f"{und}_USDC-"):
            continue
        parsed = parse_name(name)
        if not parsed:
            continue
        days = (parsed[0] - now).total_seconds() / 86400
        if 2.5 <= days <= 9.0:
            exps[name.split("-")[1]] = (parsed[0], days)
    for exp_label, (exp_dt, days) in sorted(exps.items(), key=lambda kv: abs(kv[1][1] - 5.0)):
        key = f"{und}-{exp_label}"
        if key in st["structures"] or exp_label in st["done_expiries"]:
            continue
        legs = []
        total_credit = 0.0
        width = 0.0
        for typ in ("P", "C"):
            picked = pick_spread(chain, und, exp_label, typ, spot)
            if not picked:
                legs = None; break
            short, wing, credit, w, dist = picked
            total_credit += credit
            width = max(width, w)
            legs.append({**short, "side": "sell"})
            legs.append({**wing, "side": "buy"})
            log(und, exp_label, typ, f"short={short['strike']:.0f} wing={wing['strike']:.0f}",
                f"dist={dist:.3f} credit={credit:.1f} width={w:.0f}")
        if not legs:
            log(und, exp_label, "no clean spreads"); continue
        credit = total_credit
        iv_avg = sum(l["iv"] for l in legs if l["side"] == "sell") / 2
        log(und, exp_label, f"spot={spot:.0f} rv={rv:.2f} iv={iv_avg:.0f}",
            f"credit={credit:.1f} width={width:.0f}")
        if credit < 0.10 * width:
            log(und, "credit too thin"); continue
        if iv_avg < 45 or iv_avg < rv * 100 * 1.10:
            log(und, "iv not above realised"); continue
        max_loss = width - credit
        qty = math.floor((cfg["risk"] / max_loss) / cfg["step"]) * cfg["step"]
        qty = min(qty, cfg["cap"])
        if qty < cfg["step"]:
            log(und, "qty below step"); continue
        tradable = tradable_symbols(cfg["pred"])
        if tradable and not all(l["symbol"] in tradable for l in legs):
            log(und, "legs not tradable on predicted yet"); continue
        # wings first (never naked), then shorts
        opened = []
        for leg in sorted(legs, key=lambda x: 0 if x["side"] == "buy" else 1):
            if place(st, leg["symbol"], leg["side"], qty, cfg["dec"]):
                opened.append(leg)
            else:
                log(und, "leg failed", leg["symbol"])
            time.sleep(2)
        if len(opened) < 4:
            # unwind whatever opened, in reverse safety order
            for leg in opened:
                place(st, leg["symbol"],
                      "sell" if leg["side"] == "buy" else "buy",
                      qty, cfg["dec"])
                time.sleep(2)
            st["done_expiries"].append(exp_label); save_state(st)
            return
        st["structures"][key] = {
            "underlying": und, "expiry": exp_label, "qty": qty,
            "credit_per_coin": credit, "legs": legs,
            "opened_at": now.isoformat(), "spot_open": spot}
        save_state(st)
        log("opened", key, "qty", qty, "credit total", round(credit * qty))
        return

def main():
    now = datetime.now(timezone.utc)
    st = load_state()
    acc = api("/v1/account")
    equity = float(acc["equity"])
    pos = positions()
    log(f"equity={equity:.2f} pos={list(pos)} counter={st['counter']}",
        "structures", list(st["structures"]))
    day = now.strftime("%Y-%m-%d")
    if st["day"] != day:
        st["day"], st["day_open"] = day, equity
    st["peak"] = max(st["peak"], equity)
    hours_left = (DEADLINE - now).total_seconds() / 3600
    chain = deribit_chain()
    # management of open structures
    for key, struct in list(st["structures"].items()):
        cfg = UNDERLYINGS[struct["underlying"]]
        spot, _rv = spot_and_rv(cfg)
        cost = 0.0; quotes_ok = True
        for leg in struct["legs"]:
            q = chain.get(leg["symbol"])
            if not q or q.get("bid_price") is None or q.get("ask_price") is None:
                quotes_ok = False; break
            cost += (q["ask_price"] if leg["side"] == "sell"
                     else -q["bid_price"])
        credit = struct["credit_per_coin"]
        short_put = min(l["strike"] for l in struct["legs"]
                        if l["side"] == "sell" and l["type"] == "P")
        short_call = max(l["strike"] for l in struct["legs"]
                         if l["side"] == "sell" and l["type"] == "C")
        exp_dt = parse_name(struct["legs"][0]["symbol"])[0]
        hrs_exp = (exp_dt - now).total_seconds() / 3600
        log(key, f"spot={spot:.0f} buyback={cost:.1f} credit={credit:.1f}",
            f"shorts {short_put:.0f}/{short_call:.0f} hrs_exp={hrs_exp:.0f}")
        width_now = max(
            short_put - min(l["strike"] for l in struct["legs"] if l["type"] == "P"),
            max(l["strike"] for l in struct["legs"] if l["type"] == "C") - short_call)
        if credit < 0.08 * max(1.0, width_now):
            log(key, "thin-credit structure: close")
            close_structure(st, key, struct, chain)
        elif hours_left < 1.5:
            log(key, "deadline flatten"); close_structure(st, key, struct, chain)
        elif spot < short_put or spot > short_call:
            log(key, "spot crossed short strike: stop")
            close_structure(st, key, struct, chain)
        elif quotes_ok and cost >= 2.2 * credit:
            log(key, "stop 2.2x credit"); close_structure(st, key, struct, chain)
        elif quotes_ok and cost <= 0.35 * credit and hrs_exp > 24:
            log(key, "take profit 65%"); close_structure(st, key, struct, chain)
        elif hrs_exp < 6 and (spot < short_put * 1.015 or spot > short_call * 0.985):
            log(key, "expiry pin risk: close")
            close_structure(st, key, struct, chain)
    # equity guards
    day_dd = equity / st["day_open"] - 1
    peak_dd = equity / st["peak"] - 1
    if (day_dd < -0.015 or peak_dd < -0.03) and st["structures"]:
        log(f"guard close all day_dd={day_dd:.4f} peak_dd={peak_dd:.4f}")
        for key, struct in list(st["structures"].items()):
            close_structure(st, key, struct, chain)
        st["halt_until"] = time.time() + 24 * 3600
        save_state(st); return
    if time.time() < st["halt_until"] or hours_left < 30:
        save_state(st); return
    # open one structure per underlying (check every step, state-gated)
    for und, cfg in UNDERLYINGS.items():
        if any(s["underlying"] == und for s in st["structures"].values()):
            continue
        try:
            open_structure(st, und, cfg, chain, now)
        except Exception as e:
            log("open failed", und, str(e)[:140])
    try:
        fills = api("/v1/fills?limit=100")
        n = len(fills.get("items", fills if isinstance(fills, list) else []))
        log("fills", n)
    except Exception as e:
        log("fills check failed", str(e)[:100])
    save_state(st)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("step failed", repr(e)[:200]); sys.exit(1)
