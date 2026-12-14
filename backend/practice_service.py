import math
import json
import uuid
from collections import Counter
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Tuple

from database.mysql_connection import get_connection
from backend.sql_practice_runner import SQLPracticeError, execute_read_only_query


PRACTICE_CATEGORIES = (
    "DSA Practice",
    "SQL Practice",
    "Technical Practice",
)
MOCK_INTERVIEW_PREFIX = "Mock Interview"
SESSION_STARTED = "Started"
SESSION_COMPLETED = "Completed"
QUESTION_CATEGORIES = (*PRACTICE_CATEGORIES, "Technical MCQs")
QUESTION_KINDS = {"DSA Practice": "coding", "SQL Practice": "sql", "Technical MCQs": "mcq"}
QUESTION_PROGRESS_STATUSES = ("Not Started", "In Progress", "Completed")
QUESTION_PROGRESS_ONLY_STATUSES = ("Not Started", "In Progress", "Completed")


class PracticeSessionNotFoundError(LookupError):
    """Raised when a practice session does not exist."""


class PracticeSessionAlreadyCompletedError(ValueError):
    """Raised when a completed session is submitted again."""


class PracticeResultAlreadySavedError(ValueError):
    """Raised when a session already has a saved result."""


class CompanyNotFoundError(LookupError):
    """Raised when an optional company association is invalid."""


@contextmanager
def _cursor(dictionary: bool = False) -> Iterator[Tuple[Any, Any]]:
    connection = get_connection()
    cursor = None
    try:
        cursor = connection.cursor(dictionary=True) if dictionary else connection.cursor()
        yield connection, cursor
    finally:
        if cursor is not None:
            cursor.close()
        connection.close()


@contextmanager
def _transaction(dictionary: bool = False) -> Iterator[Tuple[Any, Any]]:
    with _cursor(dictionary=dictionary) as (connection, cursor):
        transaction_started = False
        try:
            connection.start_transaction()
            transaction_started = True
            yield connection, cursor
            connection.commit()
        except Exception:
            if transaction_started:
                connection.rollback()
            raise


def _validate_session_values(
    session_type: str,
    topic: str,
    company_id: Optional[int],
) -> Tuple[str, str, Optional[int]]:
    if not isinstance(session_type, str) or not session_type.strip():
        raise ValueError("Practice category is required.")
    session_type = session_type.strip()
    if len(session_type) > 50:
        raise ValueError("Practice category must be 50 characters or fewer.")
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("Topic is required.")
    topic = topic.strip()
    if len(topic) > 100:
        raise ValueError("Topic must be 100 characters or fewer.")
    if company_id is not None and (
        isinstance(company_id, bool) or not isinstance(company_id, int)
    ):
        raise ValueError("Company ID must be an integer or None.")
    return session_type, topic, company_id


def _validate_company(cursor, company_id: Optional[int]) -> None:
    if company_id is None:
        return
    cursor.execute(
        "SELECT company_id FROM companies WHERE company_id = %s FOR UPDATE",
        (company_id,),
    )
    if cursor.fetchone() is None:
        raise CompanyNotFoundError(f"Company ID {company_id} does not exist.")


def _prepare_result_values(
    score: Optional[float],
    total_questions: int,
    correct_answers: int,
    feedback: Optional[str],
    weak_topics: Optional[str],
) -> Tuple[float, int, int, Optional[str], Optional[str]]:
    if isinstance(total_questions, bool) or not isinstance(total_questions, int):
        raise ValueError("Total questions must be a whole number greater than zero.")
    if total_questions <= 0:
        raise ValueError("Total questions must be greater than zero for a scored session.")
    if isinstance(correct_answers, bool) or not isinstance(correct_answers, int):
        raise ValueError("Correct answers must be a whole number.")
    if correct_answers < 0 or correct_answers > total_questions:
        raise ValueError("Correct answers must be between zero and total questions.")
    if score is None:
        score = correct_answers * 100 / total_questions
    if isinstance(score, bool):
        raise ValueError("Score must be between 0 and 100.")
    try:
        score = float(score)
    except (TypeError, ValueError) as error:
        raise ValueError("Score must be between 0 and 100.") from error
    if not math.isfinite(score) or score < 0 or score > 100:
        raise ValueError("Score must be between 0 and 100.")
    feedback = feedback.strip() or None if feedback is not None else None
    weak_topics = weak_topics.strip() or None if weak_topics is not None else None
    return round(score, 2), total_questions, correct_answers, feedback, weak_topics


def _session_select_sql() -> str:
    return """
        SELECT
            session.session_id,
            session.company_id,
            company.company_name,
            session.session_type,
            session.topic,
            session.started_at,
            session.completed_at,
            session.status,
            result.result_id,
            result.score,
            result.total_questions,
            result.correct_answers,
            result.feedback,
            result.weak_topics,
            result.created_at AS result_created_at
        FROM practice_sessions AS session
        LEFT JOIN companies AS company ON company.company_id = session.company_id
        LEFT JOIN practice_results AS result
            ON result.result_id = (
                SELECT latest.result_id
                FROM practice_results AS latest
                WHERE latest.session_id = session.session_id
                ORDER BY latest.created_at DESC, latest.result_id DESC
                LIMIT 1
            )
    """


def get_company_options() -> List[Dict[str, Any]]:
    """Return company IDs and names for optional session associations."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT company_id, company_name FROM companies "
            "ORDER BY company_name, company_id"
        )
        return cursor.fetchall()


def get_question_topics(category: str) -> List[str]:
    """Return active question topics for one category."""
    if category not in QUESTION_CATEGORIES:
        raise ValueError("Unknown practice category.")
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT DISTINCT topic FROM practice_questions "
            "WHERE category = %s AND is_active = TRUE ORDER BY topic",
            (category,),
        )
        return [row["topic"] for row in cursor.fetchall()]


def get_question_list(
    category: str,
    topic: Optional[str] = None,
    difficulty: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return question metadata without answer keys or solutions."""
    if category not in QUESTION_CATEGORIES:
        raise ValueError("Unknown practice category.")
    conditions = ["category = %s", "is_active = TRUE"]
    parameters: List[Any] = [category]
    if topic:
        conditions.append("topic = %s")
        parameters.append(topic)
    if difficulty:
        conditions.append("difficulty = %s")
        parameters.append(difficulty)
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT question_id, category, question_kind, topic, difficulty, title, prompt "
            "FROM practice_questions WHERE "
            + " AND ".join(conditions)
            + " ORDER BY display_order, title, question_id",
            tuple(parameters),
        )
        return cursor.fetchall()


def _decode_json(value: Optional[str], default: Any) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def get_question_details(
    question_id: str,
    reveal_answers: bool = False,
) -> Optional[Dict[str, Any]]:
    """Return a question bundle, hiding answer keys until submission/review."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT question.question_id, question.category, question.question_kind,
                question.topic, question.difficulty, question.title, question.prompt,
                question.explanation, question.sql_dataset_id, dataset.dataset_name
            FROM practice_questions AS question
            LEFT JOIN practice_sql_datasets AS dataset
                ON dataset.dataset_id = question.sql_dataset_id
            WHERE question.question_id = %s AND question.is_active = TRUE
            """,
            (question_id,),
        )
        question = cursor.fetchone()
        if question is None:
            return None
        cursor.execute(
            "SELECT option_id, option_key, option_text, is_correct "
            "FROM practice_question_options WHERE question_id = %s "
            "ORDER BY display_order, option_key",
            (question_id,),
        )
        options = cursor.fetchall()
        if not reveal_answers:
            for option in options:
                option.pop("is_correct", None)
        question["options"] = options
        question["coding_details"] = None
        question["sql_details"] = None
        question["dataset_tables"] = []
        if question["question_kind"] == "coding":
            cursor.execute(
                "SELECT input_description, output_description, constraints_text, "
                "starter_code, reference_solution, solution_explanation "
                "FROM practice_coding_details WHERE question_id = %s",
                (question_id,),
            )
            question["coding_details"] = cursor.fetchone()
        elif question["question_kind"] == "sql":
            cursor.execute(
                "SELECT reference_query, solution_explanation "
                "FROM practice_sql_details WHERE question_id = %s",
                (question_id,),
            )
            question["sql_details"] = cursor.fetchone()
            cursor.execute(
                "SELECT table_name, columns_json, rows_json "
                "FROM practice_sql_dataset_tables WHERE dataset_id = %s "
                "ORDER BY display_order, table_name",
                (question["sql_dataset_id"],),
            )
            question["dataset_tables"] = [
                {
                    "table_name": row["table_name"],
                    "columns": _decode_json(row["columns_json"], []),
                    "rows": _decode_json(row["rows_json"], []),
                }
                for row in cursor.fetchall()
            ]
        cursor.execute(
            "SELECT case_kind, input_payload, expected_output, display_order, is_sample "
            "FROM practice_test_cases WHERE question_id = %s "
            "AND is_sample = TRUE AND is_hidden = FALSE "
            "ORDER BY display_order, test_case_id",
            (question_id,),
        )
        test_cases = cursor.fetchall()
        for test_case in test_cases:
            if question["question_kind"] == "sql" and not reveal_answers:
                test_case.pop("expected_output", None)
            else:
                test_case["expected_output"] = _decode_json(
                    test_case["expected_output"],
                    test_case["expected_output"],
                )
            test_case["input_payload"] = _decode_json(
                test_case["input_payload"],
                test_case["input_payload"],
            )
        question["test_cases"] = test_cases
        if reveal_answers:
            question["explanation"] = question["explanation"]
        else:
            question.pop("explanation", None)
    return question


def _validate_question_session(cursor, session_id: int, question_id: str) -> Dict[str, Any]:
    cursor.execute(
        "SELECT status, session_type, topic FROM practice_sessions "
        "WHERE session_id = %s FOR UPDATE",
        (session_id,),
    )
    session = cursor.fetchone()
    if session is None:
        raise PracticeSessionNotFoundError(
            f"Practice session ID {session_id} does not exist."
        )
    if str(session[0]).casefold() == SESSION_COMPLETED.casefold():
        raise PracticeSessionAlreadyCompletedError(
            f"Practice session ID {session_id} is already completed."
        )
    cursor.execute(
        "SELECT category, question_kind, topic, is_active FROM practice_questions "
        "WHERE question_id = %s",
        (question_id,),
    )
    question = cursor.fetchone()
    if question is None or not question[3]:
        raise ValueError("This practice question is not available.")
    if session[1] != question[0]:
        raise ValueError("The question category does not match this practice session.")
    if session[2] != question[2]:
        raise ValueError("The question topic does not match this practice session.")
    return {
        "category": question[0],
        "question_kind": question[1],
        "topic": question[2],
    }


def _next_attempt_number(cursor, session_id: int, question_id: str) -> int:
    cursor.execute(
        "SELECT COALESCE(MAX(attempt_number), 0) AS last_attempt_number "
        "FROM practice_question_attempts WHERE session_id = %s AND question_id = %s",
        (session_id, question_id),
    )
    row = cursor.fetchone()
    last_attempt_number = (
        row["last_attempt_number"] if isinstance(row, dict) else row[0]
    )
    return int(last_attempt_number) + 1


def _insert_question_attempt(
    cursor,
    session_id: int,
    question_id: str,
    attempt_number: int,
    selected_option_id: Optional[str],
    submitted_answer: Optional[str],
    is_correct: Optional[bool],
    score_awarded: Optional[float],
    execution_output: Optional[str],
    attempt_status: str = "Submitted",
) -> str:
    attempt_id = str(uuid.uuid4())
    cursor.execute(
        """
        INSERT INTO practice_question_attempts (
            attempt_id, session_id, question_id, attempt_number,
            selected_option_id, submitted_answer, is_correct,
            score_awarded, execution_output, attempt_status
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            attempt_id,
            session_id,
            question_id,
            attempt_number,
            selected_option_id,
            submitted_answer,
            is_correct,
            score_awarded,
            execution_output,
            attempt_status,
        ),
    )
    return attempt_id


def get_question_progress(
    category: str,
    topic: Optional[str] = None,
    difficulty: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return active question metadata with the latest persisted progress status."""
    if category not in QUESTION_CATEGORIES:
        raise ValueError("Unknown practice category.")
    if status is not None and status not in QUESTION_PROGRESS_STATUSES:
        raise ValueError("Unknown question progress status.")
    conditions = ["question.category = %s", "question.is_active = TRUE"]
    parameters: List[Any] = [category]
    if topic:
        conditions.append("question.topic = %s")
        parameters.append(topic)
    if difficulty:
        conditions.append("question.difficulty = %s")
        parameters.append(difficulty)
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT question.question_id, question.category, question.question_kind,
                question.topic, question.difficulty, question.title, question.prompt,
                progress.attempt_status AS saved_progress,
                legacy.submitted_answer AS legacy_answer,
                legacy.is_correct AS legacy_correct
            FROM practice_questions AS question
            LEFT JOIN practice_question_attempts AS progress
                ON progress.attempt_id = (
                    SELECT state.attempt_id
                    FROM practice_question_attempts AS state
                    WHERE state.question_id = question.question_id
                    AND state.attempt_status IN ('Not Started', 'In Progress', 'Completed')
                    ORDER BY state.attempted_at DESC, state.attempt_id DESC
                    LIMIT 1
                )
            LEFT JOIN practice_question_attempts AS legacy
                ON legacy.attempt_id = (
                    SELECT answer.attempt_id
                    FROM practice_question_attempts AS answer
                    WHERE answer.question_id = question.question_id
                    AND answer.attempt_status = 'Submitted'
                    ORDER BY answer.attempted_at DESC, answer.attempt_id DESC
                    LIMIT 1
                )
            WHERE """
            + " AND ".join(conditions)
            + " ORDER BY question.display_order, question.title, question.question_id",
            tuple(parameters),
        )
        questions = cursor.fetchall()
    for question in questions:
        if question["saved_progress"] in QUESTION_PROGRESS_STATUSES:
            status = question["saved_progress"]
        elif question["legacy_answer"] and question["legacy_correct"] is None:
            status = "In Progress"
        elif question["legacy_correct"] is not None:
            status = "Completed"
        else:
            status = "Not Started"
        question["progress_status"] = status
        question.pop("saved_progress", None)
        question.pop("legacy_answer", None)
        question.pop("legacy_correct", None)
    return [
        question
        for question in questions
        if status is None or question["progress_status"] == status
    ]


def set_question_progress(question_id: str, status: str) -> None:
    """Persist question progress without storing an answer or grading result."""
    if status not in QUESTION_PROGRESS_STATUSES:
        raise ValueError("Status must be Not Started, In Progress, or Completed.")
    with _transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT category, topic FROM practice_questions "
            "WHERE question_id = %s AND is_active = TRUE FOR UPDATE",
            (question_id,),
        )
        question = cursor.fetchone()
        if question is None:
            raise ValueError("This practice question is not available.")
        cursor.execute(
            """
            SELECT attempt_id
            FROM practice_question_attempts
            WHERE question_id = %s
            AND attempt_status IN ('Not Started', 'In Progress', 'Completed')
            ORDER BY attempted_at DESC, attempt_id DESC
            LIMIT 1
            FOR UPDATE
            """,
            (question_id,),
        )
        progress_row = cursor.fetchone()
        if progress_row is not None:
            cursor.execute(
                "UPDATE practice_question_attempts "
                "SET attempt_status = %s, attempted_at = CURRENT_TIMESTAMP "
                "WHERE attempt_id = %s",
                (status, progress_row["attempt_id"]),
            )
            return

        cursor.execute(
            """
            SELECT session_id
            FROM practice_sessions
            WHERE session_type = %s AND topic = %s AND status = %s
            ORDER BY started_at DESC, session_id DESC
            LIMIT 1
            FOR UPDATE
            """,
            (question["category"], question["topic"], SESSION_STARTED),
        )
        session = cursor.fetchone()
        if session is None:
            cursor.execute(
                """
                INSERT INTO practice_sessions (company_id, session_type, topic, status)
                VALUES (NULL, %s, %s, %s)
                """,
                (question["category"], question["topic"], SESSION_STARTED),
            )
            session_id = cursor.lastrowid
        else:
            session_id = session["session_id"]
        attempt_number = _next_attempt_number(cursor, session_id, question_id)
        _insert_question_attempt(
            cursor,
            session_id,
            question_id,
            attempt_number,
            None,
            None,
            None,
            None,
            None,
            status,
        )


def submit_mcq_attempt(
    session_id: int,
    question_id: str,
    selected_option_id: str,
) -> Dict[str, Any]:
    """Validate and save an MCQ answer without returning answer keys early."""
    with _transaction() as (_, cursor):
        question = _validate_question_session(cursor, session_id, question_id)
        if question["question_kind"] != "mcq":
            raise ValueError("This question is not a multiple-choice question.")
        cursor.execute(
            "SELECT is_correct FROM practice_question_options "
            "WHERE option_id = %s AND question_id = %s",
            (selected_option_id, question_id),
        )
        option = cursor.fetchone()
        if option is None:
            raise ValueError("Select one of this question's answer options.")
        is_correct = bool(option[0])
        attempt_number = _next_attempt_number(cursor, session_id, question_id)
        attempt_id = _insert_question_attempt(
            cursor,
            session_id,
            question_id,
            attempt_number,
            selected_option_id,
            None,
            is_correct,
            100.0 if is_correct else 0.0,
            None,
        )
    return {
        "attempt_id": attempt_id,
        "attempt_number": attempt_number,
        "is_correct": is_correct,
    }


def submit_coding_attempt(
    session_id: int,
    question_id: str,
    submitted_answer: str,
) -> Dict[str, Any]:
    """Save a coding response without executing or automatically grading it."""
    if not isinstance(submitted_answer, str) or not submitted_answer.strip():
        raise ValueError("Enter a solution before submitting.")
    if len(submitted_answer) > 100_000:
        raise ValueError("Solution must be 100,000 characters or fewer.")
    with _transaction() as (_, cursor):
        question = _validate_question_session(cursor, session_id, question_id)
        if question["question_kind"] != "coding":
            raise ValueError("This question is not a coding problem.")
        attempt_number = _next_attempt_number(cursor, session_id, question_id)
        attempt_id = _insert_question_attempt(
            cursor,
            session_id,
            question_id,
            attempt_number,
            None,
            submitted_answer,
            None,
            None,
            None,
        )
    return {"attempt_id": attempt_id, "attempt_number": attempt_number, "is_correct": None}


def submit_sql_attempt(
    session_id: int,
    question_id: str,
    query: str,
) -> Dict[str, Any]:
    """Run a SQL answer only in a fresh, read-only in-memory practice dataset."""
    question = get_question_details(question_id, reveal_answers=True)
    if question is None or question["question_kind"] != "sql":
        raise ValueError("This SQL practice question is not available.")
    if not question["test_cases"]:
        raise ValueError("This SQL question has no expected result configured.")
    if len(question["test_cases"]) != 1:
        raise ValueError("This SQL question has an unsupported test configuration.")
    case = question["test_cases"][0]
    if not isinstance(case.get("expected_output"), dict):
        raise ValueError("This SQL question has invalid expected-result data.")
    result = execute_read_only_query(
        query,
        question["dataset_tables"],
        case["expected_output"],
    )
    with _transaction() as (_, cursor):
        validated_question = _validate_question_session(cursor, session_id, question_id)
        if validated_question["question_kind"] != "sql":
            raise ValueError("This question is not a SQL exercise.")
        attempt_number = _next_attempt_number(cursor, session_id, question_id)
        attempt_id = _insert_question_attempt(
            cursor,
            session_id,
            question_id,
            attempt_number,
            None,
            query,
            result["is_correct"],
            100.0 if result["is_correct"] else 0.0,
            json.dumps({"columns": result["columns"], "rows": result["rows"]}),
        )
    return {
        "attempt_id": attempt_id,
        "attempt_number": attempt_number,
        "is_correct": result["is_correct"],
        "columns": result["columns"],
        "rows": result["rows"],
    }


def get_session_question_attempts(session_id: int) -> List[Dict[str, Any]]:
    """Return the latest submitted attempt for each question in a session."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT attempt.attempt_id, attempt.question_id, attempt.attempt_number,
                attempt.selected_option_id, attempt.submitted_answer,
                attempt.is_correct, attempt.score_awarded, attempt.execution_output,
                attempt.attempt_status, attempt.attempted_at,
                question.category, question.question_kind, question.topic,
                question.title
            FROM practice_question_attempts AS attempt
            JOIN practice_questions AS question
                ON question.question_id = attempt.question_id
            WHERE attempt.session_id = %s
            AND attempt.attempt_status = 'Submitted'
            AND attempt.attempt_number = (
                SELECT MAX(latest.attempt_number)
                FROM practice_question_attempts AS latest
                WHERE latest.session_id = attempt.session_id
                AND latest.question_id = attempt.question_id
                AND latest.attempt_status = 'Submitted'
            )
            ORDER BY attempt.attempted_at, question.display_order, question.title
            """,
            (session_id,),
        )
        return cursor.fetchall()


def complete_question_session(session_id: int) -> Dict[str, Any]:
    """Save the aggregate result for a session's latest question attempts atomically."""
    with _transaction(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT status FROM practice_sessions WHERE session_id = %s FOR UPDATE",
            (session_id,),
        )
        session = cursor.fetchone()
        if session is None:
            raise PracticeSessionNotFoundError(
                f"Practice session ID {session_id} does not exist."
            )
        if str(session["status"]).casefold() == SESSION_COMPLETED.casefold():
            raise PracticeSessionAlreadyCompletedError(
                f"Practice session ID {session_id} is already completed."
            )
        cursor.execute(
            "SELECT result_id FROM practice_results WHERE session_id = %s FOR UPDATE",
            (session_id,),
        )
        if cursor.fetchone() is not None:
            raise PracticeResultAlreadySavedError(
                f"A result already exists for practice session ID {session_id}."
            )
        cursor.execute(
            """
            SELECT question.topic, attempt.is_correct
            FROM practice_question_attempts AS attempt
            JOIN practice_questions AS question
                ON question.question_id = attempt.question_id
            WHERE attempt.session_id = %s
            AND attempt.attempt_status = 'Submitted'
            AND attempt.attempt_number = (
                SELECT MAX(latest.attempt_number)
                FROM practice_question_attempts AS latest
                WHERE latest.session_id = attempt.session_id
                AND latest.question_id = attempt.question_id
                AND latest.attempt_status = 'Submitted'
            )
            """,
            (session_id,),
        )
        attempts = cursor.fetchall()
        attempted_count = len(attempts)
        graded_attempts = [attempt for attempt in attempts if attempt["is_correct"] is not None]
        correct_count = sum(bool(attempt["is_correct"]) for attempt in graded_attempts)
        score = (
            round(correct_count * 100 / len(graded_attempts), 2)
            if graded_attempts
            else None
        )
        weak_topics = sorted(
            {
                attempt["topic"]
                for attempt in graded_attempts
                if attempt["is_correct"] is False and attempt["topic"]
            }
        )
        if attempts:
            cursor.execute(
                """
                INSERT INTO practice_results (
                    session_id, score, total_questions, correct_answers,
                    feedback, weak_topics
                ) VALUES (%s, %s, %s, %s, NULL, %s)
                """,
                (
                    session_id,
                    score,
                    attempted_count,
                    correct_count if graded_attempts else None,
                    ", ".join(weak_topics) or None,
                ),
            )
        cursor.execute(
            "UPDATE practice_sessions SET status = %s, completed_at = CURRENT_TIMESTAMP "
            "WHERE session_id = %s",
            (SESSION_COMPLETED, session_id),
        )
    return {
        "attempted_questions": attempted_count,
        "graded_questions": len(graded_attempts),
        "correct_answers": correct_count if graded_attempts else None,
        "score": score,
        "weak_topics": weak_topics,
    }


def create_practice_session(
    session_type: str,
    topic: str,
    company_id: Optional[int] = None,
    ) -> int:
    """Create a Started session and return its generated session_id."""
    session_type, topic, company_id = _validate_session_values(
        session_type, topic, company_id
    )
    with _transaction() as (_, cursor):
        _validate_company(cursor, company_id)
        cursor.execute(
            """
            INSERT INTO practice_sessions (company_id, session_type, topic, status)
            VALUES (%s, %s, %s, %s)
            """,
            (company_id, session_type, topic, SESSION_STARTED),
        )
        return cursor.lastrowid


def complete_practice_session(session_id: int) -> None:
    """Mark an unscored session Completed and timestamp its completion."""
    with _transaction() as (_, cursor):
        cursor.execute(
            "SELECT status FROM practice_sessions WHERE session_id = %s FOR UPDATE",
            (session_id,),
        )
        session = cursor.fetchone()
        if session is None:
            raise PracticeSessionNotFoundError(
                f"Practice session ID {session_id} does not exist."
            )
        if str(session[0]).casefold() == SESSION_COMPLETED.casefold():
            raise PracticeSessionAlreadyCompletedError(
                f"Practice session ID {session_id} is already completed."
            )
        cursor.execute(
            """
            UPDATE practice_sessions
            SET status = %s, completed_at = CURRENT_TIMESTAMP
            WHERE session_id = %s
            """,
            (SESSION_COMPLETED, session_id),
        )


def save_practice_result(
    session_id: int,
    total_questions: int,
    correct_answers: int,
    score: Optional[float] = None,
    feedback: Optional[str] = None,
    weak_topics: Optional[str] = None,
    ) -> int:
    """Save a result and complete its session atomically."""
    values = _prepare_result_values(
        score,
        total_questions,
        correct_answers,
        feedback,
        weak_topics,
    )
    with _transaction() as (_, cursor):
        cursor.execute(
            "SELECT status FROM practice_sessions WHERE session_id = %s FOR UPDATE",
            (session_id,),
        )
        session = cursor.fetchone()
        if session is None:
            raise PracticeSessionNotFoundError(
                f"Practice session ID {session_id} does not exist."
            )
        cursor.execute(
            "SELECT result_id FROM practice_results WHERE session_id = %s FOR UPDATE",
            (session_id,),
        )
        if cursor.fetchone() is not None:
            raise PracticeResultAlreadySavedError(
                f"A result already exists for practice session ID {session_id}."
            )
        score, total_questions, correct_answers, feedback, weak_topics = values
        cursor.execute(
            """
            INSERT INTO practice_results (
                session_id, score, total_questions, correct_answers,
                feedback, weak_topics
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                session_id,
                score,
                total_questions,
                correct_answers,
                feedback,
                weak_topics,
            ),
        )
        result_id = cursor.lastrowid
        cursor.execute(
            """
            UPDATE practice_sessions
            SET status = %s, completed_at = CURRENT_TIMESTAMP
            WHERE session_id = %s
            """,
            (SESSION_COMPLETED, session_id),
        )
        return result_id


def _history_filters(
    category: Optional[str],
    topic: Optional[str],
    company_id: Optional[int],
    status: Optional[str] = None,
    ) -> Tuple[str, Tuple[Any, ...]]:
    conditions = []
    parameters = []
    if category:
        if category == "Mock Interviews":
            conditions.append("session.session_type LIKE %s")
            parameters.append(f"{MOCK_INTERVIEW_PREFIX}%")
        else:
            conditions.append("session.session_type = %s")
            parameters.append(category)
    if topic:
        conditions.append("session.topic = %s")
        parameters.append(topic)
    if company_id is not None:
        conditions.append("session.company_id = %s")
        parameters.append(company_id)
    if status:
        conditions.append("session.status = %s")
        parameters.append(status)
    where_clause = " WHERE " + " AND ".join(conditions) if conditions else ""
    return where_clause, tuple(parameters)


def get_practice_history(
    category: Optional[str] = None,
    topic: Optional[str] = None,
    company_id: Optional[int] = None,
    status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
    """Return session history, optionally filtered by category/topic/company/status."""
    where_clause, parameters = _history_filters(category, topic, company_id, status)
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            _session_select_sql()
            + where_clause
            + " ORDER BY COALESCE(session.completed_at, session.started_at) DESC, "
            "session.session_id DESC",
            parameters,
        )
        return cursor.fetchall()


def get_recent_sessions(limit: int = 8) -> List[Dict[str, Any]]:
    """Return the most recent sessions."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("Limit must be a non-negative integer.")
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            _session_select_sql()
            + " ORDER BY COALESCE(session.completed_at, session.started_at) DESC, "
            "session.session_id DESC LIMIT %s",
            (limit,),
        )
        return cursor.fetchall()


def get_session_details(session_id: int) -> Optional[Dict[str, Any]]:
    """Return a session and its latest result, or None when not found."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            _session_select_sql() + " WHERE session.session_id = %s",
            (session_id,),
        )
        return cursor.fetchone()


def get_practice_summary() -> Dict[str, Any]:
    """Return database-derived session, legacy, and per-question totals."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM practice_sessions) AS total_sessions,
                (
                    SELECT COUNT(*) FROM practice_sessions
                    WHERE LOWER(TRIM(COALESCE(status, ''))) = 'completed'
                ) AS completed_sessions,
                (SELECT AVG(score) FROM practice_results) AS average_score,
                (
                    SELECT COALESCE(SUM(total_questions), 0)
                    FROM practice_results
                ) AS total_questions_attempted
            """
        )
        row = cursor.fetchone() or {}
        cursor.execute(
            """
            SELECT
                COUNT(*) AS attempted_questions,
                COALESCE(SUM(CASE WHEN attempt.is_correct IS NOT NULL THEN 1 ELSE 0 END), 0)
                    AS graded_questions,
                COALESCE(SUM(CASE WHEN attempt.is_correct = TRUE THEN 1 ELSE 0 END), 0)
                    AS correct_answers
            FROM practice_question_attempts AS attempt
            WHERE attempt.attempt_status = 'Submitted'
            AND attempt.attempt_number = (
                SELECT MAX(latest.attempt_number)
                FROM practice_question_attempts AS latest
                WHERE latest.session_id = attempt.session_id
                AND latest.question_id = attempt.question_id
                AND latest.attempt_status = 'Submitted'
            )
            """
        )
        attempt_totals = cursor.fetchone() or {}
        cursor.execute(
            """
            SELECT
                COALESCE(SUM(result.total_questions), 0) AS total_questions,
                COALESCE(SUM(CASE WHEN result.correct_answers IS NOT NULL
                    THEN result.total_questions ELSE 0 END), 0) AS graded_questions,
                COALESCE(SUM(result.correct_answers), 0) AS correct_answers
            FROM practice_results AS result
            WHERE NOT EXISTS (
                SELECT 1 FROM practice_question_attempts AS attempt
                WHERE attempt.session_id = result.session_id
                AND attempt.attempt_status = 'Submitted'
            )
            """
        )
        legacy_totals = cursor.fetchone() or {}
        attempted_questions = (
            int(attempt_totals.get("attempted_questions") or 0)
            + int(legacy_totals.get("total_questions") or 0)
        )
        graded_questions = (
            int(attempt_totals.get("graded_questions") or 0)
            + int(legacy_totals.get("graded_questions") or 0)
        )
        correct_answers = (
            int(attempt_totals.get("correct_answers") or 0)
            + int(legacy_totals.get("correct_answers") or 0)
        )
        return {
            "total_sessions": int(row.get("total_sessions") or 0),
            "completed_sessions": int(row.get("completed_sessions") or 0),
            "average_score": (
                round(float(row["average_score"]), 2)
                if row.get("average_score") is not None
                else None
            ),
            "total_questions_attempted": attempted_questions,
            "attempted_questions": attempted_questions,
            "completed_questions": attempted_questions,
            "accuracy_percent": (
                round(correct_answers * 100 / graded_questions, 2)
                if graded_questions
                else None
            ),
        }


def get_topic_performance() -> List[Dict[str, Any]]:
    """Combine legacy session results and latest per-question attempt scores by topic."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT
                session.topic,
                COUNT(session.session_id) AS session_count,
                AVG(result.score) AS average_score,
                COUNT(result.score) AS scored_count,
                COALESCE(SUM(result.total_questions), 0) AS total_questions,
                COALESCE(SUM(result.correct_answers), 0) AS correct_answers
            FROM practice_sessions AS session
            LEFT JOIN (
                SELECT session_id, AVG(score) AS score,
                    SUM(total_questions) AS total_questions,
                    SUM(correct_answers) AS correct_answers
                FROM practice_results
                GROUP BY session_id
            ) AS result ON result.session_id = session.session_id
            WHERE session.topic IS NOT NULL AND TRIM(session.topic) <> ''
            AND NOT EXISTS (
                SELECT 1 FROM practice_question_attempts AS attempt
                WHERE attempt.session_id = session.session_id
                AND attempt.attempt_status = 'Submitted'
            )
            GROUP BY session.topic
            """
        )
        legacy_rows = cursor.fetchall()
        cursor.execute(
            """
            SELECT
                question.topic,
                COUNT(DISTINCT attempt.session_id) AS session_count,
                AVG(CASE WHEN attempt.is_correct IS NOT NULL
                    THEN CASE WHEN attempt.is_correct = TRUE THEN 100.0 ELSE 0.0 END
                    ELSE NULL END) AS average_score,
                SUM(CASE WHEN attempt.is_correct IS NOT NULL THEN 1 ELSE 0 END) AS scored_count,
                COUNT(*) AS total_questions,
                SUM(CASE WHEN attempt.is_correct = TRUE THEN 1 ELSE 0 END) AS correct_answers
            FROM practice_question_attempts AS attempt
            JOIN practice_questions AS question
                ON question.question_id = attempt.question_id
            WHERE attempt.attempt_status = 'Submitted'
            AND attempt.attempt_number = (
                SELECT MAX(latest.attempt_number)
                FROM practice_question_attempts AS latest
                WHERE latest.session_id = attempt.session_id
                AND latest.question_id = attempt.question_id
                AND latest.attempt_status = 'Submitted'
            )
            GROUP BY question.topic
            """
        )
        attempt_rows = cursor.fetchall()
    combined = {}
    for row in legacy_rows + attempt_rows:
        topic = row["topic"]
        entry = combined.setdefault(
            topic,
            {
                "topic": topic,
                "session_count": 0,
                "total_questions": 0,
                "correct_answers": 0,
                "_weighted_score": 0.0,
                "_scored_count": 0,
            },
        )
        entry["session_count"] += int(row.get("session_count") or 0)
        entry["total_questions"] += int(row.get("total_questions") or 0)
        entry["correct_answers"] += int(row.get("correct_answers") or 0)
        scored_count = int(row.get("scored_count") or 0)
        if row.get("average_score") is not None and scored_count:
            entry["_weighted_score"] += float(row["average_score"]) * scored_count
            entry["_scored_count"] += scored_count
    for entry in combined.values():
        scored_count = entry.pop("_scored_count")
        weighted_score = entry.pop("_weighted_score")
        entry["average_score"] = (
            round(weighted_score / scored_count, 2) if scored_count else None
        )
    return sorted(
        combined.values(),
        key=lambda row: (-row["session_count"], row["topic"].casefold()),
    )


def get_category_distribution() -> List[Dict[str, Any]]:
    """Return real session counts grouped into practice categories."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT
                CASE
                    WHEN session_type LIKE 'Mock Interview%' THEN 'Mock Interviews'
                    ELSE session_type
                END AS category,
                COUNT(*) AS session_count
            FROM practice_sessions
            GROUP BY category
            ORDER BY session_count DESC, category
            """
        )
        return cursor.fetchall()


def get_score_history() -> List[Dict[str, Any]]:
    """Return average scored results grouped by their recorded date."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            """
            SELECT DATE(result.created_at) AS activity_date,
                AVG(result.score) AS average_score,
                COUNT(*) AS result_count
            FROM practice_results AS result
            GROUP BY DATE(result.created_at)
            ORDER BY activity_date
            """
        )
        rows = cursor.fetchall()
    for row in rows:
        if row.get("average_score") is not None:
            row["average_score"] = round(float(row["average_score"]), 2)
    return rows


def get_weak_topics() -> List[Dict[str, Any]]:
    """Aggregate legacy weak-topic text and incorrect latest question attempts."""
    with _cursor(dictionary=True) as (_, cursor):
        cursor.execute(
            "SELECT result.weak_topics FROM practice_results AS result "
            "WHERE result.weak_topics IS NOT NULL AND TRIM(result.weak_topics) <> '' "
            "AND NOT EXISTS (SELECT 1 FROM practice_question_attempts AS attempt "
            "WHERE attempt.session_id = result.session_id "
            "AND attempt.attempt_status = 'Submitted')"
        )
        records = cursor.fetchall()
        cursor.execute(
            """
            SELECT question.topic, COUNT(*) AS count
            FROM practice_question_attempts AS attempt
            JOIN practice_questions AS question
                ON question.question_id = attempt.question_id
            WHERE attempt.is_correct = FALSE
            AND attempt.attempt_status = 'Submitted'
            AND attempt.attempt_number = (
                SELECT MAX(latest.attempt_number)
                FROM practice_question_attempts AS latest
                WHERE latest.session_id = attempt.session_id
                AND latest.question_id = attempt.question_id
                AND latest.attempt_status = 'Submitted'
            )
            GROUP BY question.topic
            """
        )
        incorrect_attempts = cursor.fetchall()
    counts = Counter()
    labels = {}
    for record in records:
        raw_topics = record["weak_topics"]
        for topic in raw_topics.replace(";", ",").replace("|", ",").replace("\n", ",").split(","):
            normalized = topic.strip().casefold()
            if normalized:
                counts[normalized] += 1
                labels.setdefault(normalized, topic.strip())
    for row in incorrect_attempts:
        normalized = row["topic"].strip().casefold()
        counts[normalized] += int(row["count"])
        labels.setdefault(normalized, row["topic"].strip())
    return [
        {"topic": labels[topic], "count": count}
        for topic, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]