import streamlit as st
from mysql.connector import Error as MySQLError

from backend.company_service import add_company


st.title("Companies")
st.write("Keep company placement details in one place.")

with st.form("add_company_form"):
    st.subheader("Add a company")

    company_name = st.text_input("Company name *", max_chars=150)

    left_column, right_column = st.columns(2)
    with left_column:
        job_role = st.text_input("Job role", max_chars=150)
        package = st.text_input("Package", max_chars=50)
        drive_date = st.date_input("Drive date", value=None)
    with right_column:
        status = st.text_input("Status", value="Upcoming", max_chars=30)
        application_deadline = st.date_input("Application deadline", value=None)

    eligibility = st.text_area("Eligibility")
    selection_process = st.text_area("Selection process")

    submitted = st.form_submit_button("Add company", type="primary")

if submitted:
    if not company_name.strip():
        st.error("Company name is required.")
    else:
        try:
            company_id = add_company(
                company_name=company_name,
                job_role=job_role,
                package=package,
                eligibility=eligibility,
                drive_date=drive_date,
                application_deadline=application_deadline,
                selection_process=selection_process,
                status=status,
            )
        except MySQLError as error:
            st.error(f"Could not save the company to the database: {error}")
        else:
            st.success(
                f"Added {company_name.strip()} successfully (company ID: {company_id})."
            )