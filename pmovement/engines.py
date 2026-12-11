#!/usr/bin/env python3
"""Engine detectors E1..E6. Each detect_* takes an AS-OF view:
    m          market view (pmv_lib.universe item)
    hist_yes   [(ts,px)] YES-token price series up to the as-of time
    now        epoch seconds of the view
    bks        {side: live book} for forward mode, {} for retro
and returns (cand, None) or (None, reject_reason).
cand always describes a LONG bracket on the chosen side: buy at entry,
sell at target, die at kill or kill_ts. Retro mode models prices as
side-YES px (mirror 1-px for NO)."""
from pmv_lib import cfg, px_stats, round_to_tick


def side_series(hist_yes, side):
    if side == "yes":
        return hist_yes
    return [(t, 1.0 - p) for t, p in hist_yes]


def _cand(engine, m, side, tick, now, entry, target, kill, kill_ts, cause, eta_h):
    entry = round_to_tick(entry, tick)
    target = round_to_tick(target, tick, up=True)
    kill = round_to_tick(kill, tick)
    if target <= entry or kill >= entry or entry <= 0.002:
        return None, "bracket-degenerate"
    gain = (target - entry) / entry
    loss = (entry - kill) / entry
    p_star = loss / (gain + loss)
    vel = gain / max(eta_h, 1) * 24 * 100
    g = cfg()["gates"]
    # per-engine velocity floors (retro and forward grade identically): decay-grind E4
    # and the slow E7 holds are legitimately below the scalp floor
    vfloor = g.get("vel_floor_override", {}).get(engine, g["vel_min_pct_day"])
    if vel < vfloor:
        return None, f"velocity {vel:.1f}%/d < floor {vfloor}"
    vel_cap = (g.get("vel_cap_override", {}).get(engine, g["vel_max_pct_day"])
               if entry > 0.10 else 30.0)  # cheap ticks are %-large by nature
    if vel > vel_cap:
        return None, f"velocity {vel:.1f}%/d > trap-cap"
    return {
        "engine": engine, "slug": m["slug"], "question": m["question"], "event": m["event"],
        "side": side, "token": m["tokens"][side], "tick": tick,
        "entry": entry, "target": target, "kill": kill,
        "open_ts": now, "kill_ts": kill_ts, "eta_h": eta_h,
        "gain_pct": round(gain * 100, 2), "loss_pct": round(loss * 100, 2),
        "p_star": round(p_star, 3), "vel_day": round(vel, 2),
        "cause": cause, "end_ts": m["end_ts"], "vol24": m["vol24"],
        "tags": m["tags"][:3], "strike": m.get("strike"),
        "spec": cfg().get("spec_version", "v1"),
    }, None


def _maker_entry(bk, tick, fallback_px):
    if bk and bk.get("ask"):
        return bk["ask"] - tick
    return fallback_px


def gates_live(cand, bk):
    """gates needing the LIVE book (forward only). None => passes."""
    if not bk or bk.get("bid") is None or bk.get("ask") is None:
        return "no-live-book"
    spread = bk["ask"] - bk["bid"]
    g = cfg()["gates"]
    lim = g["spread_cheap_max"] if cand["entry"] <= 0.10 else g["spread_mid_max"]
    if spread > lim + 1e-9:   # float-tolerant boundary
        return f"spread {spread:.3f} > {lim}"
    edge = cand["target"] - cand["entry"]
    if edge < g["edge_over_spread_min"] * spread / 2.0 - 1e-9:
        return f"edge {edge:.3f} < {g['edge_over_spread_min']}x half-spread"
    if edge < 2 * cand["tick"]:
        return "edge < 2 ticks"
    if cand["vel_day"] < g.get("vel_floor_override", {}).get(
            cand["engine"], g["vel_min_pct_day"]):
        return f"velocity {cand['vel_day']}%/d < floor"
    return None


# ------------------------------------------------------------- E4 decay ------
def detect_E4(m, hist_yes, now, bks=None, side="yes"):
    c = cfg()["engines"]["E4"]
    hist = side_series(hist_yes, side)
    if len(hist) < 200 * HIST_FACTOR:
        return None, "thin-history"
    st = px_stats(hist)
    px = hist[-1][1]
    h_end = (m["end_ts"] - now) / 3600
    if not (c["end_h_lo"] <= h_end <= c["end_h_hi"]):
        return None, "horizon-out-of-band"
    if not (c["px_lo"] <= px <= c["px_hi"]):
        return None, "px-out-of-band"
    if st["slope_hr"] < c["slope_c_min"]:          # our side must be grinding UP
        return None, "no-upward-drift"
    if st["r2"] < cfg()["gates"]["stability_min"]:
        return None, f"rough-path r2={st['r2']:.2f}"
    # quietness must hold RECENTLY (last 48h): a step that printed four days ago
    # does not poison today's grind, it only proves the market can step.
    tail48 = [p for t, p in hist if t >= now - 48 * 3600]
    if tail48 and max(abs(b - a) for a, b in zip(tail48, tail48[1:])) > c["jump_max"]:
        return None, "step-news-jump-in-window"
    entry = _maker_entry((bks or {}).get(side), m["tick"], px)
    eta_h = min(cfg()["gates"]["horizon_max_h"], max(24, h_end - 6))
    target = entry * (1 + c["target_rel"])
    kill = entry * (1 - c["kill_rel"])
    return _cand("E4", m, side, m["tick"], now, entry, target,
                 kill, min(now + eta_h * 3600, m["end_ts"] - 6 * 3600),
                 f"hazard-decay: {side.upper()} grinds +{st['slope_hr']*100:.2f}c/h "
                 f"smoothly (r2={st['r2']:.2f}); burn rate is mechanical", eta_h)


# ------------------------------------------------------------- E3 runup ------
def detect_E3(m, hist_yes, now, bks=None):
    c = cfg()["engines"]["E3"]
    hist = hist_yes
    if len(hist) < 100:
        return None, "thin-history"
    st = px_stats(hist)
    px = hist[-1][1]
    h_end = (m["end_ts"] - now) / 3600
    if not (c["end_h_lo"] <= h_end <= c["end_h_hi"]):
        return None, "no-dated-catalyst-window"
    if not (c["px_lo"] <= px <= c["px_hi"]):
        return None, "not-longshot-band"
    t48 = now - 48 * 3600
    px48 = next((p for t, p in reversed(hist) if t <= t48), None)
    if px48 is None:
        return None, "thin-history"
    mom = px - px48
    tick = m["tick"]
    if mom < c["mom_ticks_min"] * tick or (st and st["slope_hr"] <= 0):
        return None, "no-runup-momentum"
    entry = _maker_entry((bks or {}).get("yes"), tick, px)
    # v2 (pre-registered from the 27d retro): brackets must be expressible on the
    # market's tick grid — a 10% target that costs 1 tick of a 1c grid on a 5c leg
    # is noise-suicide, not a trade
    tgt = max(entry * c["target_rel"], 5 * tick)
    kl = max(entry * c["kill_rel"], 4 * tick)
    if tgt / entry > 0.30 or kl / entry > 0.35:
        return None, "tick-grid too coarse for bracket"
    target = entry + tgt
    kill = entry - kl
    eta_h = max(12, h_end - 12)
    return _cand("E3", m, "yes", tick, now, entry, target, kill,
                 m["end_ts"] - 12 * 3600,
                 f"pre-catalyst runup: +{mom*100:.1f}c/48h into {h_end:.0f}h-dated event; "
                 f"exit T-12h, never hold through the catalyst", eta_h)


# ------------------------------------------------------------- E1 grind ------
def detect_E1(m, hist_yes, now, bks=None):
    c = cfg()["engines"]["E1"]
    hist = hist_yes
    if len(hist) < 60:
        return None, "thin-history"
    st = px_stats(hist)
    px = hist[-1][1]
    h_end = (m["end_ts"] - now) / 3600
    if not (c["end_h_lo"] <= h_end <= c["end_h_hi"]):
        return None, "resolution-window-mismatch"
    if not (c["px_lo"] <= px <= c["px_hi"]):
        return None, "fav-price-out-of-grind-band"
    if st and st["slope_hr"] < 0:
        return None, "grinding-against-us"
    entry = _maker_entry((bks or {}).get("yes"), m["tick"], px)
    target = min(entry + c["target_c_max"], 0.97)
    if target - entry < c["target_c_min"]:
        target = min(entry + c["target_c_min"], 0.97)
        if target - entry < m["tick"] * 2:
            return None, "no-room-to-0.97"
    kill = entry - c["kill_c"]
    eta_h = min(48, max(12, h_end - 2))
    return _cand("E1", m, "yes", m["tick"], now, entry, target, kill,
                 m["end_ts"] - 2 * 3600,
                 "settlement grind: favourite <0.97, resolution imminent "
                 "(DECIDED required — LLM gate in forward mode)", eta_h)


def e1_llm_check(m, hist_yes):
    from pmv_lib import llm
    px = hist_yes[-1][1] if hist_yes else m.get("bid")
    prompt = (f"Market: {m['question']}\nEvent: {m['event']}\n"
              f"Resolution deadline: {m['end_raw']}\nCurrent YES price: {px:.3f}\n"
              f"Tags: {','.join(m['tags'][:6])}\n"
              f"Is the outcome ALREADY fixed by math/logistics as of today (December 2026)?")
    out = llm(prompt)
    if not out:
        return None
    line = out.strip().splitlines()[0]
    return line[:140] if line.upper().startswith("DECIDED") else None


# ------------------------------------------------------------- E5 wick -------
def detect_E5(m, hist_yes, now, bks=None, side="yes"):
    c = cfg()["engines"]["E5"]
    tick = m["tick"]
    hist = side_series(hist_yes, side)
    if len(hist) < 288:
        return None, "thin-history"
    h_end = (m["end_ts"] - now) / 3600
    if h_end < 48:
        return None, "catalyst-inside-window"
    a0 = now - c["anchor_h"] * 3600
    win = [p for t, p in hist if t >= a0]
    pre = [p for t, p in hist if now - 7 * 86400 <= t < a0]
    if len(win) < 40 or len(pre) < 40:
        return None, "thin-history"
    med = sorted(win)[len(win) // 2]
    med_pre = sorted(pre)[len(pre) // 2]
    if abs(med - med_pre) > c["anchor_stab_max"]:
        return None, "anchor-drifting"
    px = win[-1]
    low = min(win[-12:])          # wick is fresh (last ~60min)
    threshold = max(c["wick_ticks_min"] * tick,
                    c["wick_range_mult"] * (max(win) - min(win)) * 0.25)
    # v2 (pre-registered from the 27d retro): enter only AFTER the tape turns —
    # the first higher print confirms the sweep is over, we pay ~1 extra tick
    # to dodge wicks that are actually informed-flow trends beginning.
    if med - low < threshold:
        return None, "no-fresh-wick"
    if px <= low + 0.5 * tick:
        return None, "no-reversion-confirmation"
    if px > low + 3 * tick:
        return None, "reversion-almost-done"
    entry = px
    target = med
    if target - entry < 2 * tick:
        return None, "reversion-too-small"
    kill = low - c["kill_below_ticks"] * tick
    return _cand("E5", m, side, tick, now, entry, target, kill,
                 now + c["window_h"] * 3600,
                 f"forced-flow wick: {low:.3f} vs stable 48h anchor {med:.3f}; "
                 f"enter after the sweep prints, ride the reversion",
                 c["window_h"] * 0.5)


# ------------------------------------------------------------- E2 lag --------
def detect_E2(m, hist_yes, now, bks=None, spot_now=None, spot_prev=None):
    c = cfg()["engines"]["E2"]
    if not (spot_now and spot_prev) or m["strike"] is None:
        return None, "no-reference"
    move = (spot_now - spot_prev) / spot_prev
    if abs(move) < c["spot_move_min"]:
        return None, "spot-move-too-small"
    q = m["question"].lower()
    down_sem = any(w in q for w in ("below", "under", "dip", "drop to", "low"))
    yes_dir = -1 if down_sem else 1          # sign of the YES response to a spot rise
    desired = 1 if yes_dir * move > 0 else -1  # which side should RISE
    side = "yes" if desired > 0 else "no"
    hist = side_series(hist_yes, side)
    tail = [p for t, p in hist if t >= now - 1800]
    if len(tail) < 2:
        return None, "no-fresh-price"
    px = hist[-1][1]
    pm_move = hist[-1][1] - tail[0]
    if desired > 0 and pm_move >= 0.005:
        return None, "already-repriced"
    if desired < 0 and pm_move <= -0.005:
        return None, "already-repriced"
    tick = m["tick"]
    entry = _maker_entry((bks or {}).get(side), tick, px)
    target = entry + max(2 * tick, entry * c["target_rel"])
    kill = entry - max(2 * tick, entry * c["kill_rel"])
    cand, err = _cand("E2", m, side, tick, now, entry, target, kill,
                      now + c["window_h"] * 3600,
                      f"quote-lag: reference {move*100:+.2f}% in 30m vs tape {pm_move*100:+.2f}c "
                      f"— stale {side.upper()} must catch up", c["window_h"])
    if cand:
        cand["ref_sym"] = _sym_of(m, c)
    return cand, err


def _sym_of(m, c):
    q = m["question"].lower()
    for sym in ("btc", "bitcoin"):
        if sym in q:
            return "BTCUSDT"
    for sym in ("eth", "ethereum"):
        if sym in q:
            return "ETHUSDT"
    if "sol" in q:
        return "SOLUSDT"
    if "xrp" in q:
        return "XRPUSDT"
    return None


# ------------------------------------------------------------- E6 structure --
def detect_E6a(event_legs, now):
    """neg-risk Dutch-book overround -> ride NO-side convergence on the liquid legs.
    event_legs: market views with l['_bk'] = live YES book."""
    c = cfg()["engines"]["E6"]
    legs = [l for l in event_legs if l.get("_bk") and l["_bk"].get("ask")]
    if len(legs) < 3:
        return []
    over = sum(l["_bk"]["ask"] for l in legs) - 1.0
    if over < c["overround_min"]:
        return []
    out = []
    for l in legs:
        bk = l["_bk"]
        pyes = (bk["bid"] + bk["ask"]) / 2
        if not (c["px_lo"] <= pyes <= c["px_hi"]):
            continue
        if l["vol24"] < cfg()["universe"]["min_volume24hr"]:
            continue
        tick = l["tick"]
        entry = (1 - bk["bid"]) - tick            # NO ask = 1 - YES bid
        target = entry + c["close_frac"] * over
        kill = entry - 3 * tick
        h_end = (l["end_ts"] - now) / 3600
        eta_h = min(72, max(12, h_end - 6))
        cand, err = _cand("E6", l, "no", tick, now, entry, target, kill,
                          now + eta_h * 3600,
                          f"neg-risk Dutch book {over*100:.1f}c over $1 across {len(legs)} "
                          f"legs — arb bots compress it; ride the convergence", eta_h)
        if cand:
            out.append((cand, None))
    return out


def e6_pairs(markets):
    """crypto BARRIER ('hit/reach/touch') markets: same asset+strike, nested windows."""
    import re
    fams = {}
    for m in markets:
        q = m["question"].lower()
        if not any(w in q for w in ("hit", "reach", "touch")) or not m["strike"]:
            continue
        asset = next((a for a in ("bitcoin", "btc", "ethereum", "eth", "solana", "sol", "xrp")
                      if re.search(rf"\b{a}\b", q)), None)
        if asset:
            fams.setdefault((asset, m["strike"]), []).append(m)
    pairs = []
    for legs in fams.values():
        legs = sorted(legs, key=lambda x: x["end_ts"])
        pairs += list(zip(legs, legs[1:]))
    return pairs


def detect_E6b(m_short, m_long, px_short, px_long, now):
    c = cfg()["engines"]["E6"]
    tick = m_long["tick"]
    gap = px_short - px_long
    if gap < c["inversion_ticks_min"] * tick:
        return None, "no-inversion"
    entry = px_long
    target = entry + c["close_frac"] * gap
    kill = entry - 3 * tick
    eta_h = max(12, min(96, (m_short["end_ts"] - now) / 3600 + 12))
    return _cand("E6b", m_long, "yes", tick, now, entry, target, kill,
                 now + eta_h * 3600,
                 f"term-structure inversion: longer barrier {px_long:.3f} < shorter "
                 f"{px_short:.3f} same strike — arb enforces monotonicity", eta_h)


DETECTORS = {"E1": detect_E1, "E3": detect_E3, "E4": detect_E4, "E5": detect_E5}

# Scaling factor for history-length thresholds: 1.0 for 5-min bar replay, 0.5 for
# hourly-book datasets. Set before calling detectors when the cadence differs.
HIST_FACTOR = 1.0


# ------------------------------------------------- E7 slow certainty holds ---
def detect_E7a(m, hist_yes, now, bks=None, second_px=0.0, rival_drop=0.0):
    """Leader accumulation in a shrinking multi-candidate field: buy the dominant
    leg after rivals' mass has been collapsing; sell the grind, never the finish."""
    c = cfg()["engines"]["E7a"]
    hist = hist_yes
    if len(hist) < 200 * HIST_FACTOR:
        return None, "thin-history"
    px = hist[-1][1]
    h_end = (m["end_ts"] - now) / 3600
    if h_end < c["end_h_min"]:
        return None, "field-resolving-too-soon"          # that's E1/E6 territory
    if not (c["px_lo"] <= px <= c["px_hi"]):
        return None, "leader-px-out-of-band"
    if px < c["dominance_min"] * max(second_px, 0.001):
        return None, "not-dominant-leader"
    if rival_drop < c["rival_drop_min"]:
        return None, "field-not-narrowing"
    st = px_stats(hist)
    if st["slope_hr"] < c["slope_c_min"]:
        return None, "leader-not-accumulating"
    tick = m["tick"]
    entry = _maker_entry((bks or {}).get("yes"), tick, px)
    target = entry + max(4 * tick, entry * 0.02)
    kill = entry - max(6 * tick, entry * 0.045)
    drift_h = (target - entry) / st["slope_hr"]
    eta_h = min(c["hold_h"], max(48, drift_h))
    return _cand("E7a", m, "yes", tick, now, entry, target, kill,
                 now + eta_h * 3600,
                 f"leader accumulation: field share {px:.2f} vs rival {second_px:.2f}, "
                 f"rival mass -{rival_drop*100:.1f}c/7d (dated eliminations keep "
                 f"compressing it) — sell the grind, never the finish", eta_h)


def detect_E7b(m, hist_yes, now, bks=None):
    """Certainty hold: a 0.84-0.945 favourite weeks from resolution; FLB says the
    favourite is underpriced -> it grinds toward the 0.95 zone. Statistical bet on
    the drift, so recent quietness + positive slope are required."""
    c = cfg()["engines"]["E7b"]
    hist = hist_yes
    if len(hist) < 200 * HIST_FACTOR:
        return None, "thin-history"
    px = hist[-1][1]
    h_end = (m["end_ts"] - now) / 3600
    if not (c["end_h_lo"] <= h_end <= c["end_h_hi"]):
        return None, "horizon-out-of-band"
    if not (c["px_lo"] <= px <= c["px_hi"]):
        return None, "fav-px-out-of-band"
    st = px_stats(hist)
    if st["slope_hr"] < c["slope_c_min"]:
        return None, "fav-not-grinding-up"
    tail48 = [p for t, p in hist if t >= now - 48 * 3600]
    if tail48 and max(abs(b - a) for a, b in zip(tail48, tail48[1:])) > c["jump_max"]:
        return None, "recent-step-instability"
    tick = m["tick"]
    entry = _maker_entry((bks or {}).get("yes"), tick, px)
    target = entry + max(4 * tick, entry * c["target_rel"])
    kill = entry - max(4 * tick, entry * c["kill_rel"])
    drift_h = (target - entry) / max(st["slope_hr"], 1e-9)
    eta_h = min(336, max(48, drift_h))
    return _cand("E7b", m, "yes", tick, now, entry, target, kill,
                 now + eta_h * 3600,
                 f"certainty hold: {px:.3f} favourite, +{st['slope_hr']*100:.2f}c/day "
                 f"drift, quiet last 48h; underpriced-favourite grind, exit before "
                 f"the 0.95 zone", eta_h)


# ------------------------------------------------- E8 break-continuation -----
def detect_E8(m, hist_yes, now, bks=None):
    """Pre-registered 2026-12-11 on the trajectory study (TRAJECTORIES_2026-12.md):
    a sustained break of a dated market INTO strength (first print >= arm_px, every
    print since holds >= sustain_px, and the break came from <= from_px) marks a
    re-rating the crowd then dips its head but rarely abandons: retro maker entry at
    the break price hit .979 vs bar .881 over 146 fills / 100 events. Geometry is
    hold-to-resolution — NO stop (16.5% of such winners later dip under .50, so any
    tight stop is provably harmful); kill_px sits at catastrophe depth only and the
    real risk control is the $ size. Judge E8 only on post-ship forward data."""
    c = cfg()["engines"]["E8"]
    hist = hist_yes
    if len(hist) < 100:
        return None, "thin-history"
    px = hist[-1][1]
    h_end_h = (m["end_ts"] - now) / 3600
    if not (c["end_h_lo"] <= h_end_h <= c["end_h_hi"]):
        return None, "dte-out-of-band"
    if not (c["px_lo"] <= px <= c["px_hi"]):
        return None, "fav-px-out-of-band"
    lb = [tp for tp in hist if tp[0] >= now - c["lookback_h"] * 3600]
    armed = [t for t, p in lb if p >= c["arm_px"]]
    if not armed:
        return None, "no-break-in-lookback"
    t_arm = armed[0]
    if now - t_arm < c["sustain_h"] * 3600:
        return None, "break-too-fresh"
    since = [p for t, p in hist if t >= t_arm]
    if min(since) < c["sustain_px"]:
        return None, "broke-back-through"
    prev = [p for t, p in hist if t_arm - 72 * 3600 <= t < t_arm]
    if not prev or min(prev) > c["from_px"]:
        return None, "no-origin-below"
    tick = m["tick"]
    entry = _maker_entry((bks or {}).get("yes"), tick, px)
    if entry > c["px_hi"] or entry < c["px_lo"]:
        return None, "entry-out-of-band"
    target = c["target_px"]
    kill = c["kill_px"]
    eta_h = max(24.0, h_end_h - 6)
    return _cand("E8", m, "yes", tick, now, entry, target, kill,
                 m["end_ts"] - 6 * 3600,
                 f"break-continuation: broke {c['arm_px']:.2f} from "
                 f"{min(prev):.2f}, held >= {c['sustain_px']:.2f} for "
                 f"{(now - t_arm) / 3600:.0f}h; hold to resolution, stop-free "
                 f"(dip-under-.50 risk is priced by size, not stops)", eta_h)


# ------------------------------------------------- E9 taker favourite band ---
def detect_E9(m, hist_yes, now, bks=None):
    """R1 DOCTRINE EXCEPTION (amendment 2026-12-11, TRAJECTORIES taker re-check):
    dated favourites in .80-.93 win MORE often than the posted ASK implies
    (hit .92-1.00 vs ask bars .86-.95 across T-7d/3d/24h cuts, +$5..13 per
    100 shares after full spread). The maker grade killed this because resting
    bids only fill on dips, and dips on favourites carry real re-rating news
    (adverse selection). Taker fixes execution, not the book: we pay the spread
    on 100% of signals for a small unconditional structural bias, so gates are
    tight (spread cap, 1-tick slippage, short DTE, small clips, hold to
    resolution). Entry fill is modelled immediate (cand fill=taker)."""
    c = cfg()["engines"]["E9"]
    hist = hist_yes
    if len(hist) < 40:
        return None, "thin-history"
    h_end = (m["end_ts"] - now) / 3600
    if not (c["end_h_lo"] <= h_end <= c["end_h_hi"]):
        return None, "dte-out-of-band"
    bk = (bks or {}).get("yes")
    if not bk or bk.get("bid") is None or bk.get("ask") is None:
        return None, "no-live-book"
    if not (c["px_lo"] <= bk["bid"] <= c["px_hi"]):
        return None, "fav-bid-out-of-band"
    spread = bk["ask"] - bk["bid"]
    if spread > c["spread_max"] + 1e-9:  # float-tolerant: exactly-2c books must pass
        return None, f"spread {spread:.3f} > {c['spread_max']}"
    tick = m["tick"]
    entry = round_to_tick(bk["ask"] + c["slip_ticks"] * tick, tick, up=True)
    if entry > c["entry_max"]:
        return None, "entry-above-cap"
    target = c["target_px"]
    kill = c["kill_px"]
    eta_h = max(6.0, h_end - 6)
    cand, err = _cand("E9", m, "yes", tick, now, entry, target, kill,
                      m["end_ts"] - 6 * 3600,
                      f"taker favourite-band: bid {bk['bid']:.3f}/ask {bk['ask']:.3f}, "
                      f"{h_end:.0f}h to resolution; favourite-longshot bias pays the "
                      f"full ask ({entry:.3f}) — entry-only R1 exception, maker exits",
                      eta_h)
    if cand:
        cand["fill"] = "taker"
    return cand, err
