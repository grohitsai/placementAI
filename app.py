import streamlit as st

st.set_page_config(
    page_title="PlacementAI",
    page_icon="🎯",
    layout="wide",
)

navigation = st.navigation(
    [
        st.Page("pages/dashboard.py", title="Dashboard", default=True),
        st.Page("pages/companies.py", title="Companies"),
        st.Page("pages/calendar.py", title="Calendar"),
        st.Page("pages/study_planner.py", title="Study Planner"),
        st.Page("pages/practice.py", title="Practice"),
        st.Page("pages/assistant.py", title="AI Assistant"),
    ]
)
navigation.run()
