def get_signal(ltp, prev_close=None):
    """
    Simple high-probability signal.
    Returns "BUY", "SELL", or None.
    """
    if not ltp or not prev_close or prev_close == 0:
        return None

    change = (ltp - prev_close) / prev_close

    # Thresholds (you can tune these)
    if change >= 0.008:      # ≥ 0.8% up
        return "BUY"
    if change <= -0.008:     # ≥ 0.8% down
        return "SELL"
    return None


def calculate_change_pct(ltp, prev_close):
    if not ltp or not prev_close or prev_close == 0:
        return 0.0
    return (ltp - prev_close) / prev_close * 100