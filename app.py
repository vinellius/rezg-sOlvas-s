import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(layout="wide")

css = (Path(__file__).parent / "assets" / "styles.css").read_text(encoding="utf-8")

st.markdown(
    f"""<style>
{css}
</style>

<div class="brand-label">FaileD - a preventative detector</div>""",
    unsafe_allow_html=True,
)

with st.container(border=True, key="image-gallery"):
    for row in range(2):
        image_columns = st.columns(3)

        for column_index, column in enumerate(image_columns):
            image_index = row * 3 + column_index
            small_image = "assets/on.png" if image_index == 5 else "assets/iksz.png"

            with column:
                with st.container(key=f"gallery-big-{image_index}"):
                    st.image("assets/fan1.png", use_container_width=True)

                with st.container(key=f"gallery-small-{image_index}"):
                    st.image(small_image, use_container_width=True)

st.markdown('<h2 class="chart-heading">BMI160 Dashboard</h2>', unsafe_allow_html=True)

@st.fragment(run_every=1)
def show_live_readings():
    db_path = Path(__file__).parent / "readings.db"
    if not db_path.exists():
        st.info("No database yet. Start the serial reader to collect today's data.")
        return

    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    with closing(sqlite3.connect(db_path, timeout=5)) as connection:
        today_count = connection.execute(
            "SELECT COUNT(*) FROM readings WHERE timestamp >= ? AND timestamp < ?",
            (today.strftime("%Y-%m-%d %H:%M:%S"), tomorrow.strftime("%Y-%m-%d %H:%M:%S")),
        ).fetchone()[0]
        df = pd.read_sql_query(
            """
            SELECT timestamp, ax, ay, az
            FROM readings
            WHERE timestamp >= ? AND timestamp < ?
            ORDER BY timestamp
            """,
            connection,
            params=(
                today.strftime("%Y-%m-%d %H:%M:%S"),
                tomorrow.strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )

    st.metric("Readings today (1-second averages)", today_count)
    if df.empty:
        st.info("Waiting for today's first reading.")
        return

    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    readings = (
        df.dropna(subset=["timestamp"])
        .set_index("timestamp")[["ax", "ay", "az"]]
        .sort_index()
    )
    now = pd.Timestamp.now()

    chart_windows = [
        ("Last minute (1-second averages)", pd.Timedelta(minutes=1), "1s"),
        ("Last hour (1-minute averages)", pd.Timedelta(hours=1), "1min"),
        ("Last day (15-minute averages)", pd.Timedelta(days=1), "15min"),
    ]
    for title, duration, interval in chart_windows:
        st.subheader(title)
        window_start = now - duration
        recent = readings.loc[
            (readings.index >= max(window_start, pd.Timestamp(today)))
            & (readings.index < now)
        ]
        chart_data = recent.resample(interval, origin=window_start).mean().dropna(how="all")
        if chart_data.empty:
            st.caption("No readings in this time window yet.")
        else:
            st.line_chart(chart_data)


show_live_readings()
        