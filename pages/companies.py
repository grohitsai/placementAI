import logging
from datetime import date

import streamlit as st
from mysql.connector import Error as MySQLError

from backend import document_service
from backend.company_service import (
    CompanyHasRelatedRecordsError,
    CompanyNotFoundError,
    add_company,
    delete_company,
    get_companies,
    get_company,
    update_company,
)


logger = logging.getLogger(__name__)
DOCUMENT_REVIEW_KEY = "company_document_review"
DOCUMENT_FIELDS = (
    ("job_role", "Job role", "text"),
    ("package", "Package", "text"),
    ("eligibility", "Eligibility", "area"),
    ("drive_date", "Drive date", "date"),
    ("application_deadline", "Application deadline", "date"),
    ("selection_process", "Selection process", "area"),
    ("status", "Status", "text"),
)


def _process_document_for_review(document_id: int, company_id: int) -> None:
    try:
        extracted_details = document_service.process_document(document_id)
    except document_service.DocumentProcessingError as error:
        st.error(f"Document processing failed: {error}")
    except MySQLError:
        logger.exception("Could not process company document ID %s", document_id)
        st.error("The document could not be processed because of a database error.")
    else:
        st.session_state[DOCUMENT_REVIEW_KEY] = {
            "document_id": document_id,
            "company_id": company_id,
            "details": extracted_details,
        }
        st.rerun()


@st.dialog("Create company from PDF")
def _create_company_from_document_dialog(
    document_id: int,
    proposed_name: str,
    companies,
) -> None:
    company_name = st.text_input(
        "Company name",
        value=proposed_name or "",
        max_chars=150,
        key=f"create_document_company_name_{document_id}",
    )
    if st.button(
        "Create company",
        type="primary",
        key=f"confirm_create_document_company_{document_id}",
    ):
        if not company_name.strip():
            st.error("Company name is required.")
            return

        normalized_name = document_service.normalize_company_name(company_name)
        existing_company = next(
            (
                company
                for company in companies
                if document_service.normalize_company_name(
                    company["company_name"]
                )
                == normalized_name
            ),
            None,
        )
        if existing_company is not None:
            target_key = f"document_target_company_{document_id}"
            st.session_state[target_key] = existing_company["company_id"]
            st.session_state["company_document_notice"] = (
                f"{existing_company['company_name']} already exists; it is selected."
            )
            st.rerun()

        try:
            new_company_id = add_company(company_name=company_name.strip())
        except ValueError as error:
            st.error(str(error))
        except MySQLError:
            logger.exception(
                "Could not create a company for document ID %s",
                document_id,
            )
            st.error("The company could not be created because of a database error.")
        else:
            target_key = f"document_target_company_{document_id}"
            st.session_state[target_key] = new_company_id
            st.session_state["company_document_notice"] = (
                f"Created {company_name.strip()}. Review and approve its details below."
            )
            st.rerun()


def _render_document_review(company_id: int, companies) -> None:
    review = st.session_state.get(DOCUMENT_REVIEW_KEY)
    if not review or review["company_id"] != company_id:
        return

    st.subheader("Review extracted placement information")
    document_company_name = review["details"].get("document_company_name")
    company_names = {
        company["company_id"]: company["company_name"]
        for company in companies
    }
    target_key = f"document_target_company_{review['document_id']}"
    company_ids = list(company_names)
    if st.session_state.get(target_key) not in company_names:
        st.session_state[target_key] = (
            company_id if company_id in company_names else company_ids[0]
        )
    target_company_id = st.selectbox(
        "Save approved details to",
        options=company_ids,
        format_func=lambda selected_id: (
            f"{company_names[selected_id]} (ID: {selected_id})"
        ),
        key=target_key,
    )
    target_company_name = company_names[target_company_id]
    identity_matches = document_service.company_names_match(
        document_company_name,
        target_company_name,
    )
    confirm_identity = False
    if identity_matches:
        st.success(f"PDF company matches {target_company_name}.")
    else:
        if document_company_name:
            st.warning(
                f"The PDF identifies '{document_company_name}', but the selected "
                f"company is '{target_company_name}'. Saving is blocked until you "
                "resolve this mismatch."
            )
        else:
            st.warning(
                "The PDF company could not be identified confidently. Verify the "
                "target company before saving."
            )
        confirm_identity = st.checkbox(
            f"I verified that this PDF belongs to {target_company_name}",
            key=(
                f"confirm_document_identity_{review['document_id']}_"
                f"{target_company_id}"
            ),
        )
        if st.button(
            "Create company from PDF name",
            key=f"open_create_document_company_{review['document_id']}",
        ):
            _create_company_from_document_dialog(
                review["document_id"],
                document_company_name or "",
                companies,
            )

    st.caption(
        "Review each proposal. Only checked, non-empty fields will be saved; "
        "unchecked or unavailable fields will leave existing company data unchanged."
    )
    approved_values = {}
    for field, label, widget_type in DOCUMENT_FIELDS:
        proposal = review["details"].get(field)
        checkbox_key = f"approve_document_{review['document_id']}_{field}"
        value_key = f"document_value_{review['document_id']}_{field}"
        if widget_type == "date":
            initial_value = date.fromisoformat(proposal) if proposal else None
            approved = st.checkbox(
                f"Approve {label}",
                key=checkbox_key,
            )
            value = st.date_input(
                label,
                value=initial_value,
                key=value_key,
            )
        elif widget_type == "area":
            approved = st.checkbox(
                f"Approve {label}",
                key=checkbox_key,
            )
            value = st.text_area(
                label,
                value=proposal or "",
                key=value_key,
            )
        else:
            approved = st.checkbox(
                f"Approve {label}",
                key=checkbox_key,
            )
            value = st.text_input(
                label,
                value=proposal or "",
                key=value_key,
            )
        if approved:
            approved_values[field] = value

    submitted = st.button(
        "Save approved details",
        type="primary",
        key=f"save_approved_document_{review['document_id']}",
        disabled=not identity_matches and not confirm_identity,
        help=(
            None
            if identity_matches or confirm_identity
            else "Resolve the company identity before saving."
        ),
    )

    if submitted:
        try:
            document_service.approve_document(
                review["document_id"],
                target_company_id,
                document_company_name,
                approved_values,
                confirm_identity=confirm_identity,
            )
        except ValueError as error:
            st.error(str(error))
        except (
            document_service.DocumentNotFoundError,
            document_service.DocumentProcessingError,
            CompanyNotFoundError,
        ) as error:
            st.error(str(error))
        except MySQLError:
            logger.exception(
                "Could not save approved details for document ID %s",
                review["document_id"],
            )
            st.error(
                "Approved details were not saved because a database error occurred."
            )
        else:
            st.session_state.pop(DOCUMENT_REVIEW_KEY, None)
            st.session_state["company_document_success"] = (
                "Approved placement details were saved to the company."
            )
            st.rerun()


def _render_company_documents(companies) -> None:
    st.divider()
    st.subheader("Company documents")
    if not companies:
        st.info("Add a company before uploading its placement documents.")
        return

    company_names = {
        company["company_id"]: company["company_name"]
        for company in companies
    }
    company_id = st.selectbox(
        "Company for this document",
        options=list(company_names),
        format_func=lambda selected_id: (
            f"{company_names[selected_id]} (ID: {selected_id})"
        ),
        key="company_document_company_id",
    )

    with st.form(f"upload_company_document_{company_id}"):
        uploaded_file = st.file_uploader(
            "Upload a placement PDF "
            f"(maximum {document_service.MAX_PDF_SIZE_MB} MB)",
            type=["pdf"],
            key=f"company_document_upload_{company_id}",
        )
        upload_submitted = st.form_submit_button(
            "Upload and extract",
            type="primary",
        )

    if upload_submitted:
        if uploaded_file is None:
            st.error("Choose a PDF file to upload.")
        else:
            try:
                document_id = document_service.upload_document(
                    company_id,
                    uploaded_file.name,
                    uploaded_file.getvalue(),
                )
            except document_service.DocumentUploadError as error:
                st.error(str(error))
            except CompanyNotFoundError as error:
                st.error(str(error))
            except MySQLError:
                logger.exception(
                    "Could not save uploaded document for company ID %s",
                    company_id,
                )
                st.error("The uploaded PDF could not be saved to the database.")
            except OSError:
                logger.exception(
                    "Could not store uploaded PDF for company ID %s",
                    company_id,
                )
                st.error("The uploaded PDF could not be stored on disk.")
            else:
                _process_document_for_review(document_id, company_id)

    try:
        documents = document_service.get_company_documents(company_id)
    except MySQLError:
        logger.exception("Could not load documents for company ID %s", company_id)
        st.error("Company documents could not be loaded because of a database error.")
        return

    st.markdown("#### Processing history")
    if documents:
        st.dataframe(
            [
                {
                    "File": document["file_name"],
                    "Uploaded": document["uploaded_at"],
                    "Status": document["processing_status"],
                }
                for document in documents
            ],
            hide_index=True,
            width="stretch",
        )
        for document in documents:
            status = document["processing_status"]
            if status in (
                document_service.STATUS_FAILED,
                document_service.STATUS_REVIEW_REQUIRED,
                document_service.STATUS_PENDING,
            ):
                action = (
                    "Reopen review"
                    if status == document_service.STATUS_REVIEW_REQUIRED
                    else "Retry processing"
                )
                if st.button(
                    action,
                    key=f"reprocess_company_document_{document['document_id']}",
                ):
                    _process_document_for_review(
                        document["document_id"],
                        company_id,
                    )
    else:
        st.info("No placement PDFs have been uploaded for this company.")

    _render_document_review(company_id, companies)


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
document_success_message = st.session_state.pop("company_document_success", None)
if document_success_message:
    st.success(document_success_message)

document_notice = st.session_state.pop("company_document_notice", None)
if document_notice:
    st.info(document_notice)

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

    _render_company_documents(companies)
