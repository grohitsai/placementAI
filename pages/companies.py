import streamlit as st
from mysql.connector import Error as MySQLError

from backend.company_service import (
    CompanyHasRelatedRecordsError,
    CompanyNotFoundError,
    add_company,
    delete_company,
    get_companies,
    get_company,
    update_company,
)


@st.dialog("Confirm company deletion")
def confirm_company_deletion(company_id: int, company_name: str) -> None:
    st.warning(f"Delete {company_name} (company ID: {company_id})?")
    st.write(
        "Deletion is allowed only when the company has no related records. "
        "No dependent records will be deleted."
    )

    if st.button(
        "Delete company",
        type="primary",
        key=f"confirm_delete_company_{company_id}",
    ):
        try:
            delete_company(company_id)
        except CompanyHasRelatedRecordsError as error:
            labels = {
                "calendar_events": "calendar events",
                "company_documents": "company documents",
                "interview_research": "interview research records",
                "practice_sessions": "practice sessions",
                "study_plans": "study plans",
            }
            details = ", ".join(
                f"{count} {labels[table_name]}"
                for table_name, count in error.related_counts.items()
            )
            st.error(
                f"Cannot delete {company_name} (ID: {company_id}) because it has "
                f"related records: {details}. No records were deleted."
            )
        except CompanyNotFoundError:
            st.error(
                f"Company ID {company_id} no longer exists. Refresh the page and try again."
            )
        except MySQLError as error:
            st.error(
                "The company was not deleted because a database error occurred. "
                "No changes were committed."
            )
            st.caption(str(error))
        else:
            st.session_state["company_delete_success"] = (
                f"Deleted {company_name} (ID: {company_id})."
            )
            st.rerun()

    if st.button("Cancel", key=f"cancel_delete_company_{company_id}"):
        st.rerun()


st.title("Companies")
st.write("Keep company placement details in one place.")
delete_success_message = st.session_state.pop("company_delete_success", None)
if delete_success_message:
    st.success(delete_success_message)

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

st.divider()

try:
    companies = get_companies()
except MySQLError as error:
    st.error(f"Could not load companies from the database: {error}")
else:
    if companies:
        company_names = {
            company["company_id"]: company["company_name"]
            for company in companies
        }
        selected_company_id = st.selectbox(
            "Select a company to edit",
            options=list(company_names),
            format_func=lambda company_id: (
                f"{company_names[company_id]} (ID: {company_id})"
            ),
        )

        try:
            selected_company = get_company(selected_company_id)
        except MySQLError as error:
            st.error(f"Could not load company details: {error}")
        else:
            if selected_company is None:
                st.error("This company no longer exists. Refresh the page and try again.")
            else:
                with st.form(f"edit_company_form_{selected_company_id}"):
                    st.subheader("Edit company details")

                    edit_company_name = st.text_input(
                        "Company name *",
                        value=selected_company["company_name"],
                        max_chars=150,
                        key=f"edit_company_name_{selected_company_id}",
                    )

                    left_column, right_column = st.columns(2)
                    with left_column:
                        edit_job_role = st.text_input(
                            "Job role",
                            value=selected_company["job_role"] or "",
                            max_chars=150,
                            key=f"edit_job_role_{selected_company_id}",
                        )
                        edit_package = st.text_input(
                            "Package",
                            value=selected_company["package"] or "",
                            max_chars=50,
                            key=f"edit_package_{selected_company_id}",
                        )
                        edit_drive_date = st.date_input(
                            "Drive date",
                            value=selected_company["drive_date"],
                            key=f"edit_drive_date_{selected_company_id}",
                        )
                    with right_column:
                        edit_status = st.text_input(
                            "Status",
                            value=selected_company["status"] or "",
                            max_chars=30,
                            key=f"edit_status_{selected_company_id}",
                        )
                        edit_application_deadline = st.date_input(
                            "Application deadline",
                            value=selected_company["application_deadline"],
                            key=f"edit_application_deadline_{selected_company_id}",
                        )

                    edit_eligibility = st.text_area(
                        "Eligibility",
                        value=selected_company["eligibility"] or "",
                        key=f"edit_eligibility_{selected_company_id}",
                    )
                    edit_selection_process = st.text_area(
                        "Selection process",
                        value=selected_company["selection_process"] or "",
                        key=f"edit_selection_process_{selected_company_id}",
                    )
                    update_submitted = st.form_submit_button(
                        "Save changes",
                        type="primary",
                    )

                if update_submitted:
                    if not edit_company_name.strip():
                        st.error("Company name is required.")
                    else:
                        try:
                            update_company(
                                company_id=selected_company_id,
                                company_name=edit_company_name,
                                job_role=edit_job_role,
                                package=edit_package,
                                eligibility=edit_eligibility,
                                drive_date=edit_drive_date,
                                application_deadline=edit_application_deadline,
                                selection_process=edit_selection_process,
                                status=edit_status,
                            )
                        except ValueError as error:
                            st.error(str(error))
                        except LookupError as error:
                            st.error(str(error))
                        except MySQLError as error:
                            st.error(f"Could not update the company: {error}")
                        else:
                            st.success(
                                f"Updated {edit_company_name.strip()} successfully."
                            )
                            try:
                                companies = get_companies()
                            except MySQLError as error:
                                st.error(
                                    "The company was updated, but the list could not "
                                    f"be refreshed: {error}"
                                )

                if st.button(
                    "Delete company",
                    key=f"open_delete_company_{selected_company_id}",
                ):
                    confirm_company_deletion(
                        selected_company_id,
                        selected_company["company_name"],
                    )

        st.subheader("Saved companies")
        st.caption(f"{len(companies)} companies")
        st.dataframe(companies, hide_index=True, width="stretch")
    else:
        st.subheader("Saved companies")
        st.info("No companies have been added yet.")