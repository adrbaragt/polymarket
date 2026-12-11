#!/usr/bin/env python3
"""Bracket simulator — the single judge used by retro and forward passes.
A bracket is LONG a side: filled at `entry` by a maker bid, then either the
tape prints `target` (win), prints `kill` (capped loss), or time-dies at
`kill_ts` (exit at last mark = EXPIRED).

Conservative fill rule (the queue lesson): a resting bid at E only fills when
the tape PRINTS STRICTLY BELOW E - tick (the sweep went through the queue).
`touch` mode (optimistic: print <= E fills) is reported alongside so we see
how much of the model is queue luck."""


def simulate(cand, series, mode="conservative", tick=None):
    """series: [(ts, px)] of the SAME side, ascending, covering open_ts..kill_ts.
    Returns result dict (always) with outcome/fill/close stats."""
    tick = tick or cand.get("tick") or 0.01
    entry, target, kill = cand["entry"], cand["target"], cand["kill"]
    need = entry - tick if mode == "conservative" else entry
    fill_ts = fill_px = None
    mfe = mae = 0.0
    outcome, close_ts, close_px = None, None, None
    # TAKER entries (E9 doctrine exception): the order crosses immediately at the
    # quoted level+slippage we booked; queue rules do not apply.
    if cand.get("fill") == "taker":
        for t, p in series:
            if t >= cand["open_ts"]:
                fill_ts, fill_px = t, entry
                break
        if fill_ts is None:
            return {"outcome": "NO_FILL"}
    for t, p in series:
        if t < cand["open_ts"]:
            continue
        if fill_ts is None:
            if p <= need + 1e-12:
                fill_ts, fill_px = t, entry
                mae = min(mae, p - entry)
            continue
        # filled: walk the bracket
        mfe = max(mfe, p - entry)
        mae = min(mae, p - entry)
        if p >= target - 1e-12:
            outcome, close_ts, close_px = "TARGET", t, target
            break
        if p <= kill + 1e-12:
            # gap realism: a resting sell-ladder can only execute at the tape.
            # If the print THROUGH the kill is worse than the kill level, that is
            # the loss we take — no fantasy fills at the idealised price.
            outcome, close_ts, close_px = "KILLED", t, min(p, kill)
            break
    if fill_ts is None:
        return {"outcome": "NO_FILL"}
    if outcome is None:
        considered = [p for t, p in series if fill_ts <= t <= cand["kill_ts"]]
        last_t = max((t for t, _ in series if t >= cand["open_ts"]), default=0)
        if last_t < cand["kill_ts"]:
            # data ran out before the bracket's clock did: still alive
            return {"outcome": "ALIVE", "fill_ts": fill_ts,
                    "mfe_c": round(mfe * 100, 2), "mae_c": round(mae * 100, 2),
                    "mark_px": considered[-1] if considered else None}
        if not considered:
            return {"outcome": "NO_FILL"}
        outcome, close_ts, close_px = "EXPIRED", cand["kill_ts"], considered[-1]
    pct = (close_px / fill_px - 1.0) * 100
    hours = max(0.5, (close_ts - fill_ts) / 3600.0)
    return {
        "outcome": outcome, "fill_ts": fill_ts, "close_ts": close_ts,
        "close_px": close_px, "pct": round(pct, 2), "pct_day": round(pct / hours * 24, 2),
        "hours": round(hours, 1), "mfe_c": round(mfe * 100, 2), "mae_c": round(mae * 100, 2),
    }


def stats(rows):
    """aggregate closed bracket rows per engine."""
    out = {}
    for r in rows:
        e = r.get("engine", "?")
        d = out.setdefault(e, {"n": 0, "filled": 0, "target": 0, "killed": 0,
                               "expired": 0, "pct_sum": 0.0, "pctl_sum": 0.0,
                               "usd": 0.0, "usd_days": 0.0, "pstar_sum": 0.0,
                               "fillsum": 0})
        d["n"] += 1
        if r.get("outcome") in (None, "NO_FILL", "OPEN"):
            continue
        d["filled"] += 1
        d["pstar_sum"] += r.get("p_star", 0.0)
        if r.get("outcome") == "TARGET":
            d["target"] += 1
        elif r.get("outcome") == "KILLED":
            d["killed"] += 1
        elif r.get("outcome") == "EXPIRED":
            d["expired"] += 1
        d["pct_sum"] += r.get("pct", 0.0)
        d["pctl_sum"] += r.get("pct_day", 0.0)
        d["usd"] += r.get("usd_pnl", 0.0)
        d["usd_days"] += max(0.2, r.get("hours", 1)) / 24 * r.get("usd_size", 50)
    for d in out.values():
        f = d["filled"] or 1
        d["hit_rate"] = round(d["target"] / f, 3) if d["filled"] else None
        d["avg_pct"] = round(d["pct_sum"] / f, 2) if d["filled"] else None
        d["avg_pct_day"] = round(d["pctl_sum"] / f, 2) if d["filled"] else None
        # portfolio velocity: USD pnl per dollar-day actually deployed. Per-bracket
        # %/day averages get hijacked by fast kills; this is the honest speedometer.
        d["port_vel_day"] = (round(d["usd"] / d["usd_days"] * 100, 2)
                             if d["usd_days"] else None)
        d["avg_pstar"] = round(d["pstar_sum"] / f, 3) if d["filled"] else None
    return out
