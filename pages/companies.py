import logging
from datetime import date, datetime
from uuid import uuid4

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
PENDING_UPLOAD_KEY = "company_pending_pdf_review"
DOCUMENT_FIELDS = (
    ("job_role", "Job role", "text"),
    ("package", "Package", "text"),
    ("eligibility", "Eligibility", "area"),
    ("drive_date", "Drive date", "date"),
    ("application_deadline", "Application deadline", "date"),
    ("selection_process", "Selection process", "area"),
    ("status", "Status", "text"),
)
DIRECTORY_SORT_OPTIONS = (
    "Company name (A-Z)",
    "Drive date (ascending)",
    "Drive date (descending)",
    "Application deadline (ascending)",
    "Application deadline (descending)",
    "Recently added",
)


def _format_display_date(value) -> str:
    if value is None:
        return "Not set"
    if isinstance(value, date):
        return value.strftime("%b %d, %Y")
    return str(value)


def _document_status_color(status: str) -> str:
    return {
        document_service.STATUS_COMPLETED: "green",
        document_service.STATUS_FAILED: "red",
        document_service.STATUS_PENDING: "gray",
        document_service.STATUS_PROCESSING: "blue",
        document_service.STATUS_REVIEW_REQUIRED: "orange",
    }.get(status, "gray")


def _company_status_label(company) -> str:
    return str(company.get("status") or "Not set")


def _sortable_date(value):
    if isinstance(value, datetime):
        return value.date().toordinal()
    if isinstance(value, date):
        return value.toordinal()
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10]).toordinal()
        except ValueError:
            return None
    return None


def _recently_added_key(company):
    created_at = company.get("created_at")
    if isinstance(created_at, datetime):
        return (1, created_at.isoformat())
    if isinstance(created_at, date):
        return (1, created_at.isoformat())
    if isinstance(created_at, str) and created_at.strip():
        return (1, created_at)
    company_id = company.get("company_id", 0)
    return (0, f"{company_id:020d}")


def _filter_and_sort_companies(
    companies,
    search_term: str,
    status_filter: str,
    sort_option: str,
):
    search_text = search_term.strip().casefold()
    filtered = [
        company
        for company in companies
        if (
            not search_text
            or search_text in str(company.get("company_name") or "").casefold()
            or search_text in str(company.get("job_role") or "").casefold()
        )
        and (
            status_filter == "All statuses"
            or _company_status_label(company) == status_filter
        )
    ]

    if sort_option == "Company name (A–Z)":
        return sorted(
            filtered,
            key=lambda company: (
                str(company.get("company_name") or "").casefold(),
                company.get("company_id", 0),
            ),
        )
    if sort_option == "Recently added":
        return sorted(
            filtered,
            key=_recently_added_key,
            reverse=True,
        )

    if sort_option.startswith("Drive date"):
        field = "drive_date"
    else:
        field = "application_deadline"
    reverse = sort_option.endswith("(descending)")
    dated = []
    undated = []
    for company in filtered:
        sort_value = _sortable_date(company.get(field))
        if sort_value is None:
            undated.append(company)
        else:
            dated.append((sort_value, company))
    dated.sort(key=lambda item: item[0], reverse=reverse)
    undated.sort(
        key=lambda company: str(company.get("company_name") or "").casefold()
    )
    return [company for _, company in dated] + undated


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


@st.dialog("Create company from document")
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
        format_func=lambda selected_id: company_names[selected_id],
        key=target_key,
    )
    target_company_name = company_names[target_company_id]
    identity_matches = document_service.company_names_match(
        document_company_name,
        target_company_name,
    )
    confirm_identity = False
    if identity_matches:
        st.success(f"Document company matches {target_company_name}.")
    else:
        if document_company_name:
            st.warning(
                f"The document identifies '{document_company_name}', but the selected "
                f"company is '{target_company_name}'. Saving is blocked until you "
                "resolve this mismatch."
            )
        else:
            st.warning(
                "The document company could not be identified confidently. Verify the "
                "target company before saving."
            )
        confirm_identity = st.checkbox(
            f"I verified that this document belongs to {target_company_name}",
            key=(
                f"confirm_document_identity_{review['document_id']}_"
                f"{target_company_id}"
            ),
        )
        if st.button(
            "Create company from document name",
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


def _approved_pending_fields(upload_id: str) -> dict:
    approved_values = {}
    for field, _, widget_type in DOCUMENT_FIELDS:
        if not st.session_state.get(f"pending_approve_{upload_id}_{field}", False):
            continue
        value = st.session_state.get(f"pending_value_{upload_id}_{field}")
        if widget_type == "date":
            if value is not None:
                approved_values[field] = value
        elif isinstance(value, str) and value.strip():
            approved_values[field] = value.strip()
    return approved_values


def _render_pending_upload_review(companies) -> None:
    pending = st.session_state.get(PENDING_UPLOAD_KEY)
    if not pending:
        return

    upload_id = pending["upload_id"]
    details = pending["details"]
    if not pending.get("resolution_ready"):
        st.subheader("Review extracted placement information")
        st.caption(
            "Ollama's results are suggestions. Confirm the company name and approve "
            "only the placement fields you want saved."
        )
        extracted_name = details.get("document_company_name")
        if not extracted_name:
            st.warning(
                "The PDF did not provide a confident company name. Enter the correct "
                "name from the document; it will not be guessed."
            )

        with st.form(f"pending_document_review_{upload_id}"):
            company_name = st.text_input(
                "Company name *",
                value=extracted_name or "",
                max_chars=150,
                key=f"pending_company_name_{upload_id}",
            )
            confirm_name = st.checkbox(
                "I verified this company name against the uploaded PDF",
                key=f"pending_confirm_company_{upload_id}",
            )
            st.caption(
                "Check a field to include its reviewed value. Unchecked fields will "
                "not be written."
            )
            for field, label, widget_type in DOCUMENT_FIELDS:
                proposal = details.get(field)
                st.checkbox(
                    f"Approve {label}",
                    key=f"pending_approve_{upload_id}_{field}",
                )
                if widget_type == "date":
                    initial_value = None
                    if proposal:
                        try:
                            initial_value = date.fromisoformat(str(proposal))
                        except ValueError:
                            initial_value = None
                    st.date_input(
                        label,
                        value=initial_value,
                        key=f"pending_value_{upload_id}_{field}",
                    )
                elif widget_type == "area":
                    st.text_area(
                        label,
                        value=proposal or "",
                        key=f"pending_value_{upload_id}_{field}",
                    )
                else:
                    st.text_input(
                        label,
                        value=proposal or "",
                        key=f"pending_value_{upload_id}_{field}",
                    )
            check_company = st.form_submit_button(
                "Check company and continue",
                type="primary",
            )

        if check_company:
            if not company_name.strip():
                st.error("Enter or correct the company name before continuing.")
            elif not confirm_name:
                st.error("Confirm the company name against the uploaded PDF.")
            else:
                pending["company_name"] = company_name.strip()
                pending["approved_fields"] = _approved_pending_fields(upload_id)
                pending["matching_company_ids"] = [
                    company["company_id"]
                    for company in companies
                    if document_service.company_names_match(
                        company_name,
                        company.get("company_name"),
                    )
                ]
                pending["resolution_ready"] = True
                st.rerun()
        return

    st.markdown(f"**PDF company:** {pending['company_name']}")
    matching_ids = pending["matching_company_ids"]
    resolution = "create"
    existing_company_id = None
    if not matching_ids:
        st.info(
            f"No saved company named {pending['company_name']} was found. "
            "Approving will create a new company."
        )
    else:
        matching_companies = [
            company
            for company in companies
            if company["company_id"] in matching_ids
        ]
        if len(matching_companies) == 1:
            selected_company = matching_companies[0]
            existing_company_id = selected_company["company_id"]
        else:
            company_options = {
                company["company_id"]: company["company_name"]
                for company in matching_companies
            }
            existing_company_id = st.selectbox(
                "Choose the matching saved company",
                options=list(company_options),
                format_func=lambda company_id: company_options[company_id],
                key=f"pending_existing_company_{upload_id}",
            )
            selected_company = next(
                company
                for company in matching_companies
                if company["company_id"] == existing_company_id
            )

        st.markdown("**Existing company record**")
        with st.container(border=True):
            st.write(f"**{selected_company['company_name']}**")
            st.caption(selected_company.get("job_role") or "Job role not set")
            package_column, status_column = st.columns(2)
            with package_column:
                st.caption("Package")
                st.write(selected_company.get("package") or "Not set")
            with status_column:
                st.caption("Status")
                st.write(selected_company.get("status") or "Not set")
            date_column, deadline_column = st.columns(2)
            with date_column:
                st.caption("Drive date")
                st.write(_format_display_date(selected_company.get("drive_date")))
            with deadline_column:
                st.caption("Application deadline")
                st.write(
                    _format_display_date(
                        selected_company.get("application_deadline")
                    )
                )
            st.caption("Eligibility")
            st.write(selected_company.get("eligibility") or "Not set")
            st.caption("Selection process")
            st.write(selected_company.get("selection_process") or "Not set")
        resolution_choice = st.radio(
            "How should the existing company information be handled?",
            options=("Keep existing details", "Update placement information"),
            key=f"pending_resolution_{upload_id}",
        )
        resolution = (
            "keep"
            if resolution_choice == "Keep existing details"
            else "update"
        )

    no_update_fields = resolution == "update" and not pending["approved_fields"]
    if no_update_fields:
        st.warning("Approve at least one non-empty placement field to update.")
    if st.button(
        "Save approved document",
        type="primary",
        key=f"finalize_pending_document_{upload_id}",
        disabled=no_update_fields,
    ):
        try:
            target_company_id = document_service.finalize_uploaded_document(
                pending["file_name"],
                pending["file_bytes"],
                details.get("document_company_name"),
                pending["company_name"],
                pending["approved_fields"],
                resolution=resolution,
                existing_company_id=existing_company_id,
                confirm_company_name=True,
            )
        except ValueError as error:
            st.error(str(error))
        except document_service.DocumentProcessingError as error:
            st.error(str(error))
            if isinstance(error, document_service.CompanyResolutionError):
                pending["resolution_ready"] = False
        except MySQLError:
            logger.exception(
                "Could not finalize uploaded company PDF %s",
                pending["file_name"],
            )
            st.error(
                "The company and document were not saved because of a database error."
            )
        except OSError:
            logger.exception(
                "Could not store uploaded company PDF %s",
                pending["file_name"],
            )
            st.error(
                "The company and document were not saved because the PDF could not "
                "be stored."
            )
        else:
            st.session_state.pop(PENDING_UPLOAD_KEY, None)
            st.session_state["company_document_success"] = (
                "The approved company information and PDF were saved "
                f"successfully (company ID: {target_company_id})."
            )
            st.rerun()

    if st.button("Discard this upload", key=f"discard_pending_upload_{upload_id}"):
        st.session_state.pop(PENDING_UPLOAD_KEY, None)
        st.rerun()


def _render_saved_document_history(companies) -> None:
    st.markdown("##### Saved document history")
    company_names = {
        company["company_id"]: company["company_name"]
        for company in companies
    }
    company_id = st.selectbox(
        "View documents for",
        options=[None] + list(company_names),
        format_func=lambda selected_id: (
            "Choose a company" if selected_id is None else company_names[selected_id]
        ),
        key="document_history_company_id",
    )
    if company_id is None:
        st.caption("Choose a company to view its saved document history.")
        return

    try:
        documents = document_service.get_company_documents(company_id)
    except MySQLError:
        logger.exception("Could not load documents for company ID %s", company_id)
        st.error(
            "Company documents could not be loaded because of a database error."
        )
        return

    if documents:
        for document in documents:
            status = document["processing_status"]
            with st.container(border=True):
                file_column, uploaded_column, status_column, action_column = (
                    st.columns([3.2, 1.8, 1.5, 1.5])
                )
                with file_column:
                    st.write(document["file_name"])
                with uploaded_column:
                    st.caption("Uploaded")
                    st.write(_format_display_date(document["uploaded_at"]))
                with status_column:
                    st.caption("Status")
                    st.badge(
                        status or "Unknown",
                        color=_document_status_color(status),
                    )
                with action_column:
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
                            key=(
                                "reprocess_company_document_"
                                f"{document['document_id']}"
                            ),
                        ):
                            _process_document_for_review(
                                document["document_id"],
                                company_id,
                            )
    else:
        st.info("No placement documents have been uploaded for this company.")

    _render_document_review(company_id, companies)


def _render_document_upload(companies) -> None:
    st.markdown("#### Upload a document")
    st.caption(
        "Upload a placement PDF directly. The company is identified during review; "
        "nothing is saved until you approve the company and placement details."
    )
    with st.form("upload_company_document"):
        uploaded_file = st.file_uploader(
            "Upload a placement PDF "
            f"(maximum {document_service.MAX_PDF_SIZE_MB} MB)",
            type=["pdf"],
            key="company_document_upload",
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
                with st.spinner("Extracting text and asking Ollama for placement details..."):
                    safe_name, extracted_details = document_service.extract_uploaded_pdf(
                        uploaded_file.name,
                        uploaded_file.getvalue(),
                    )
            except document_service.DocumentUploadError as error:
                st.error(str(error))
            except document_service.DocumentProcessingError as error:
                st.error(f"Document processing failed: {error}")
            else:
                upload_id = uuid4().hex
                st.session_state[PENDING_UPLOAD_KEY] = {
                    "upload_id": upload_id,
                    "file_name": safe_name,
                    "file_bytes": uploaded_file.getvalue(),
                    "details": extracted_details,
                    "resolution_ready": False,
                }
                st.rerun()

    _render_pending_upload_review(companies)
    _render_saved_document_history(companies)


@st.dialog("Edit company")
def _edit_company_dialog(company) -> None:
    company_id = company["company_id"]
    st.caption("Update the saved details for this company.")
    with st.form(f"edit_company_form_{company_id}"):
        edit_company_name = st.text_input(
            "Company name *",
            value=company["company_name"],
            max_chars=150,
            key=f"edit_company_name_{company_id}",
        )

        role_column, package_column, status_column = st.columns(3)
        with role_column:
            edit_job_role = st.text_input(
                "Job role",
                value=company["job_role"] or "",
                max_chars=150,
                key=f"edit_job_role_{company_id}",
            )
        with package_column:
            edit_package = st.text_input(
                "Package",
                value=company["package"] or "",
                max_chars=50,
                key=f"edit_package_{company_id}",
            )
        with status_column:
            edit_status = st.text_input(
                "Status",
                value=company["status"] or "",
                max_chars=30,
                key=f"edit_status_{company_id}",
            )

        drive_column, deadline_column = st.columns(2)
        with drive_column:
            edit_drive_date = st.date_input(
                "Drive date",
                value=company["drive_date"],
                key=f"edit_drive_date_{company_id}",
            )
        with deadline_column:
            edit_application_deadline = st.date_input(
                "Application deadline",
                value=company["application_deadline"],
                key=f"edit_application_deadline_{company_id}",
            )

        edit_eligibility = st.text_area(
            "Eligibility",
            value=company["eligibility"] or "",
            key=f"edit_eligibility_{company_id}",
        )
        edit_selection_process = st.text_area(
            "Selection process",
            value=company["selection_process"] or "",
            key=f"edit_selection_process_{company_id}",
        )
        update_submitted = st.form_submit_button("Save changes", type="primary")

    if not update_submitted:
        return
    if not edit_company_name.strip():
        st.error("Company name is required.")
        return

    try:
        update_company(
            company_id=company_id,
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
        st.session_state["company_update_success"] = (
            f"Updated {edit_company_name.strip()} successfully."
        )
        st.rerun()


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


def _company_status_color(status: str) -> str:
    return {
        "active": "green",
        "completed": "green",
        "upcoming": "blue",
        "pending": "orange",
        "closed": "gray",
        "cancelled": "red",
    }.get(status.casefold(), "gray")


def _render_company_card(company) -> None:
    company_id = company["company_id"]
    company_name = company["company_name"]
    with st.container(border=True):
        name_column, edit_column, delete_column = st.columns([6, 1, 1])
        with name_column:
            st.subheader(company_name)
            st.caption(company.get("job_role") or "Job role not set")
        with edit_column:
            edit_clicked = st.button(
                "Edit",
                key=f"open_edit_company_{company_id}",
                width="stretch",
            )
        with delete_column:
            delete_clicked = st.button(
                "Delete",
                key=f"open_delete_company_{company_id}",
                width="stretch",
            )

        package_column, status_column = st.columns([2, 1])
        with package_column:
            st.caption("Package")
            st.write(company.get("package") or "Not set")
        with status_column:
            st.caption("Status")
            status = _company_status_label(company)
            st.badge(status, color=_company_status_color(status))

        drive_column, deadline_column = st.columns(2)
        with drive_column:
            st.caption("Drive date")
            st.write(_format_display_date(company.get("drive_date")))
        with deadline_column:
            st.caption("Application deadline")
            st.write(_format_display_date(company.get("application_deadline")))

        if edit_clicked:
            try:
                company_details = get_company(company_id)
            except MySQLError:
                logger.exception("Could not load company ID %s for editing", company_id)
                st.error("Company details could not be loaded because of a database error.")
            else:
                if company_details is None:
                    st.error("This company no longer exists. Refresh and try again.")
                else:
                    _edit_company_dialog(company_details)
        if delete_clicked:
            confirm_company_deletion(company_id, company_name)


st.title("Companies")
st.caption("Manage placement opportunities and add company information.")
for message_key, message_type in (
    ("company_document_success", "success"),
    ("company_document_notice", "info"),
    ("company_delete_success", "success"),
    ("company_update_success", "success"),
    ("company_add_success", "success"),
):
    message = st.session_state.pop(message_key, None)
    if message:
        getattr(st, message_type)(message)

try:
    companies = get_companies()
except MySQLError:
    logger.exception("Could not load companies from the database")
    companies = []
    company_load_error = True
else:
    company_load_error = False

st.subheader("Company Directory")
st.caption("Search, filter, and sort your saved companies.")
if company_load_error:
    st.error("The company directory could not be loaded because of a database error.")
elif not companies:
    st.info("No companies yet. Add one in the section below.")
else:
    status_options = sorted(
        {_company_status_label(company) for company in companies},
        key=str.casefold,
    )
    search_column, status_column, sort_column = st.columns([2.4, 1.2, 1.8])
    with search_column:
        search_term = st.text_input(
            "Search by company name or job role",
            key="company_directory_search",
        )
    with status_column:
        status_filter = st.selectbox(
            "Filter by status",
            options=["All statuses"] + status_options,
            key="company_directory_status",
        )
    with sort_column:
        sort_option = st.selectbox(
            "Sort by",
            options=DIRECTORY_SORT_OPTIONS,
            key="company_directory_sort",
        )

    visible_companies = _filter_and_sort_companies(
        companies,
        search_term,
        status_filter,
        sort_option,
    )
    st.caption(
        f"Showing {len(visible_companies)} of {len(companies)} "
        f"{'company' if len(companies) == 1 else 'companies'}"
    )
    if visible_companies:
        for company in visible_companies:
            _render_company_card(company)
    else:
        st.info("No companies match the current search and filters.")

st.divider()
st.subheader("Add a Company")
st.caption("Choose how you would like to add placement information.")
add_method = st.radio(
    "Add method",
    options=("Enter manually", "Upload a document"),
    horizontal=True,
    key="company_add_method",
    label_visibility="collapsed",
)

if add_method == "Enter manually":
    with st.container(border=True):
        st.markdown("#### Enter company details")
        with st.form("add_company_form"):
            company_name = st.text_input("Company name *", max_chars=150)

            role_column, package_column, status_column = st.columns(3)
            with role_column:
                job_role = st.text_input("Job role", max_chars=150)
            with package_column:
                package = st.text_input("Package", max_chars=50)
            with status_column:
                status = st.text_input("Status", value="Upcoming", max_chars=30)

            drive_column, deadline_column = st.columns(2)
            with drive_column:
                drive_date = st.date_input("Drive date", value=None)
            with deadline_column:
                application_deadline = st.date_input(
                    "Application deadline",
                    value=None,
                )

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
            except ValueError as error:
                st.error(str(error))
            except MySQLError as error:
                st.error(f"Could not save the company to the database: {error}")
            else:
                st.session_state["company_add_success"] = (
                    f"Added {company_name.strip()} successfully "
                    f"(company ID: {company_id})."
                )
                st.rerun()
else:
    with st.container(border=True):
        _render_document_upload(companies)
