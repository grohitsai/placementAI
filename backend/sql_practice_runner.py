import re
import sqlite3
import time
from typing import Any, Dict, List


class SQLPracticeError(ValueError):
	"""Raised when a submitted SQL practice query is unsafe or exceeds limits."""


IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ALLOWED_COLUMN_TYPES = {"INTEGER", "REAL", "TEXT", "BLOB", "NUMERIC"}
ALLOWED_ACTIONS = {
	sqlite3.SQLITE_SELECT,
	sqlite3.SQLITE_READ,
	sqlite3.SQLITE_FUNCTION,
	getattr(sqlite3, "SQLITE_RECURSIVE", -1),
}
ROW_LIMIT = 300
MAX_OUTPUT_BYTES = 64_000
QUERY_TIMEOUT_SECONDS = 1.0
QUERY_LENGTH_LIMIT = 10_000


def _quoted_identifier(identifier: str) -> str:
	if not isinstance(identifier, str) or not IDENTIFIER_PATTERN.fullmatch(identifier):
		raise SQLPracticeError("Dataset contains an invalid SQL identifier.")
	return f'"{identifier}"'


def _authorize(action: int, first_arg: str, second_arg: str, *_: Any) -> int:
	if action not in ALLOWED_ACTIONS:
		return sqlite3.SQLITE_DENY
	if action == sqlite3.SQLITE_FUNCTION and (second_arg or first_arg or "").casefold() == "load_extension":
		return sqlite3.SQLITE_DENY
	return sqlite3.SQLITE_OK


def _build_dataset(connection: sqlite3.Connection, tables: List[Dict[str, Any]]) -> None:
	for table in tables:
		table_name = _quoted_identifier(table["table_name"])
		columns = table.get("columns") or []
		if not columns:
			raise SQLPracticeError("Dataset tables must define at least one column.")
		column_definitions = []
		column_names = []
		for column in columns:
			column_name = _quoted_identifier(column["name"])
			column_type = str(column.get("type", "TEXT")).upper()
			if column_type not in ALLOWED_COLUMN_TYPES:
				raise SQLPracticeError("Dataset contains an unsupported column type.")
			primary_key = " PRIMARY KEY" if column.get("primary_key") else ""
			column_definitions.append(f"{column_name} {column_type}{primary_key}")
			column_names.append(column_name)
		connection.execute(
			f"CREATE TABLE {table_name} ({', '.join(column_definitions)})"
		)
		rows = table.get("rows") or []
		if rows:
			if any(len(row) != len(column_names) for row in rows):
				raise SQLPracticeError("Dataset row does not match its table schema.")
			placeholders = ", ".join("?" for _ in column_names)
			connection.executemany(
				f"INSERT INTO {table_name} VALUES ({placeholders})",
				rows,
			)


def execute_read_only_query(
	query: str,
	tables: List[Dict[str, Any]],
	expected: Dict[str, Any],
	row_limit: int = ROW_LIMIT,
	timeout_seconds: float = QUERY_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
	"""Execute a single read-only SELECT on an isolated in-memory dataset."""
	if not isinstance(query, str) or not query.strip():
		raise SQLPracticeError("Enter a SQL query.")
	if len(query) > QUERY_LENGTH_LIMIT:
		raise SQLPracticeError("Query is too long.")
	first_word = re.match(r"\s*([A-Za-z]+)", query)
	if first_word is None or first_word.group(1).upper() not in {"SELECT", "WITH"}:
		raise SQLPracticeError("Only SELECT queries and read-only CTEs are allowed.")
	if row_limit < 1 or timeout_seconds <= 0:
		raise ValueError("SQL execution limits must be positive.")

	connection = sqlite3.connect(":memory:")
	connection.enable_load_extension(False)
	if hasattr(sqlite3, "SQLITE_LIMIT_LENGTH"):
		connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_OUTPUT_BYTES)
	try:
		_build_dataset(connection, tables)
		connection.execute("PRAGMA query_only = ON")
		connection.set_authorizer(_authorize)
		deadline = time.monotonic() + timeout_seconds
		connection.set_progress_handler(
			lambda: int(time.monotonic() > deadline),
			1000,
		)
		cursor = connection.execute(query)
		columns = [column[0] for column in (cursor.description or [])]
		rows = cursor.fetchmany(row_limit + 1)
		if len(rows) > row_limit:
			raise SQLPracticeError(
				f"Query returned more than {row_limit} rows. Narrow the result set."
			)
		output_size = sum(
			len(repr(value).encode("utf-8"))
			for row in rows
			for value in row
		)
		if output_size > MAX_OUTPUT_BYTES:
			raise SQLPracticeError(
				f"Query output exceeded the {MAX_OUTPUT_BYTES}-byte limit."
			)
		actual = {
			"columns": columns,
			"rows": [list(row) for row in rows],
		}
		expected_columns = [str(column).casefold() for column in expected.get("columns", [])]
		actual_columns = [column.casefold() for column in columns]
		expected_rows = expected.get("rows", [])
		return {
			"is_correct": (
				actual_columns == expected_columns
				and actual["rows"] == expected_rows
			),
			"columns": columns,
			"rows": actual["rows"],
		}
	except sqlite3.Error as error:
		message = str(error)
		if "interrupted" in message.casefold():
			raise SQLPracticeError("Query exceeded the execution time limit.") from error
		if "string or blob too big" in message.casefold():
			raise SQLPracticeError(
				f"Query output exceeded the {MAX_OUTPUT_BYTES}-byte limit."
			) from error
		if "not authorized" in message.casefold():
			raise SQLPracticeError("Only read-only SELECT queries are allowed.") from error
		raise SQLPracticeError(f"SQL error: {message}") from error
	finally:
		connection.close()