import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import altair as alt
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
                    st.image("assets/fan1.png", width="stretch")

                with st.container(key=f"gallery-small-{image_index}"):
                    st.image(small_image, width="stretch")

st.markdown('<h2 class="chart-heading">BMI160 Dashboard</h2>', unsafe_allow_html=True)

AXES = ["X", "Y", "Z"]
LIVE_SECONDS = 10
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def line_chart(frame, y_title):
    data = frame.rename_axis("time").reset_index().melt("time", var_name="axis", value_name="value")
    chart = (
        alt.Chart(data)
        .mark_line(point=len(frame) <= 30)  # egyetlen pontból nem rajzolódna vonal
        .encode(
            x=alt.X("time:T", title=None, axis=alt.Axis(format="%H:%M:%S")),
            y=alt.Y("value:Q", title=y_title),
            color=alt.Color("axis:N", title="Axis"),
        )
    )
    st.altair_chart(chart, width="stretch")


@st.fragment(run_every=1)
def show_live_readings():
    db_path = Path(__file__).parent / "readings.db"
    if not db_path.exists():
        st.info("No database yet. Start udpLogger.py to collect today's data.")
        return

    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        with closing(sqlite3.connect(db_path, timeout=5)) as connection:
            df = pd.read_sql_query(
                """
                SELECT timestamp, vx, vy, vz
                FROM readings
                WHERE timestamp >= ? AND timestamp < ? AND vx + vy + vz > 0
                ORDER BY timestamp
                """,
                connection,
                params=(
                    today.strftime(TIME_FORMAT),
                    (today + timedelta(days=1)).strftime(TIME_FORMAT),
                ),
            )
            raw = pd.read_sql_query(
                "SELECT t, ax, ay, az FROM samples WHERE t >= ? ORDER BY t",
                connection,
                params=(now.timestamp() - LIVE_SECONDS,),
            )
    except (sqlite3.Error, pd.errors.DatabaseError):
        st.info("The database has no vibration data yet. Start udpLogger.py.")
        return

    # rezgés mg-ban; a régi (csak átlagot tartalmazó) sorokat kihagyjuk
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    vibration = df.dropna().set_index("timestamp").astype(float) * 1000
    vibration.columns = AXES

    # ha a szenzor nem válaszol, mindhárom tengely pontosan -1 vagy 0 LSB
    lsb = raw[["ax", "ay", "az"]].astype(float) * 16384
    fault = (lsb["ax"] == lsb["ay"]) & (lsb["ay"] == lsb["az"]) & lsb["ax"].isin([-1.0, 0.0])
    if not raw.empty and fault.iloc[-1]:
        st.error(
            "Sensor not responding: the ESP32 is sending, but the BMI160 returns no data. "
            "Check the sensor wiring and power, then reset the ESP32."
        )
    raw = raw[~fault]

    # élő jel mg-ban, a gravitáció (átlag) levonásával
    wave = raw[["ax", "ay", "az"]].astype(float) * 1000
    wave -= wave.mean()
    wave.columns = AXES

    left, middle, right = st.columns(3)
    left.metric("Readings today (1-second)", len(df))
    if len(raw) < 2:
        middle.metric("Vibration now (RMS)", "no signal")
        right.metric("Measured sample rate", "no signal")
    else:
        rms = (wave ** 2).sum(axis=1).mean() ** 0.5
        rate = (len(raw) - 1) / max(raw["t"].iloc[-1] - raw["t"].iloc[0], 0.001)
        middle.metric("Vibration now (RMS)", f"{rms:.1f} mg")
        right.metric("Measured sample rate", f"{rate:.0f} Hz")

    st.subheader(f"Live signal (last {LIVE_SECONDS} seconds, gravity removed)")
    if raw.empty:
        st.caption("No valid samples. Check the sensor and that udpLogger.py is running.")
    else:
        local_zone = now.astimezone().tzinfo
        wave.index = (
            pd.to_datetime(raw["t"], unit="s", utc=True).dt.tz_convert(local_zone).dt.tz_localize(None)
        )
        line_chart(wave, "Acceleration (mg)")

    chart_windows = [
        ("Vibration, last minute (1-second RMS)", pd.Timedelta(minutes=1), "1s"),
        ("Vibration, last hour (1-minute RMS)", pd.Timedelta(hours=1), "1min"),
        ("Vibration, last day (15-minute RMS)", pd.Timedelta(days=1), "15min"),
    ]
    for title, duration, interval in chart_windows:
        st.subheader(title)
        window_start = pd.Timestamp(now) - duration
        recent = vibration.loc[(vibration.index >= window_start) & (vibration.index <= now)]
        # az RMS értékeket négyzetes középpel átlagoljuk
        chart_data = (recent ** 2).resample(interval, origin=window_start).mean().dropna(how="all") ** 0.5
        if chart_data.empty:
            st.caption("No readings in this time window yet.")
        else:
            line_chart(chart_data, "RMS (mg)")


show_live_readings()
