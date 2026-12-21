strategy = st.selectbox(
    "Select Strategy",
    options=[
        "Momentum + VWAP",
        "ORB 15min",
        "ORB 30min + VWAP",
        "Previous Day High/Low Breakout",
        "Narrow CPR Breakout",
        "Gap & Go"
    ],
    index=0
)