import streamlit as st
import pandas as pd

st.title("BMI160 Dashboard")

try:
    df = pd.read_csv("rezges2.csv")

    st.write(f"Mérések száma: {len(df)}")

    st.line_chart(df[["ax", "ay", "az"]])

except:
    st.warning("Nincs mérési adat.")