
import streamlit as st
from database.mysql_connection import get_connection

st.set_page_config(
    page_title="PlacementAI",
    page_icon="🎯",
    layout="wide"
)

st.title("🎯 PlacementAI")
st.subheader("Your Personal Campus Placement Preparation Assistant")

st.write("Welcome to PlacementAI!")

try:
    connection = get_connection()
    st.success("Successfully connected to PlacementAI database!")
    connection.close()

except Exception as e:
    st.error(f"Database connection failed: {e}")
