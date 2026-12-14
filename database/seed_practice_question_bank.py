import json
from pathlib import Path
from typing import Any, Dict, Optional

from database.mysql_connection import get_connection


CATALOG_PATH = Path(__file__).with_name("question_bank_v1.json")


def _insert_if_missing(
	cursor,
	table_name: str,
	key_column: str,
	key_value: str,
	insert_sql: str,
	parameters: tuple,
) -> bool:
	cursor.execute(
		f"SELECT {key_column} FROM {table_name} WHERE {key_column} = %s",
		(key_value,),
	)
	if cursor.fetchone() is not None:
		return False
	cursor.execute(insert_sql, parameters)
	return True


def seed_question_bank(
	connection=None,
	catalog_path: Optional[Path] = None,
) -> Dict[str, int]:
	"""Insert the original v1 question catalog without replacing existing entries."""
	owns_connection = connection is None
	connection = connection or get_connection()
	counts = {"datasets": 0, "dataset_tables": 0, "questions": 0, "options": 0, "details": 0, "test_cases": 0}
	cursor = None
	transaction_started = False
	try:
		catalog_file = catalog_path or CATALOG_PATH
		catalog = json.loads(catalog_file.read_text(encoding="utf-8"))
		connection.start_transaction()
		transaction_started = True
		cursor = connection.cursor()
		dataset = catalog["dataset"]
		if _insert_if_missing(
			cursor,
			"practice_sql_datasets",
			"dataset_id",
			dataset["dataset_id"],
			"INSERT INTO practice_sql_datasets (dataset_id, dataset_name, description) "
			"VALUES (%s, %s, %s)",
			(dataset["dataset_id"], dataset["dataset_name"], dataset.get("description")),
		):
			counts["datasets"] += 1

		for table in dataset["tables"]:
			if _insert_if_missing(
				cursor,
				"practice_sql_dataset_tables",
				"table_id",
				table["table_id"],
				"""
				INSERT INTO practice_sql_dataset_tables (
					table_id, dataset_id, table_name, columns_json, rows_json, display_order
				) VALUES (%s, %s, %s, %s, %s, %s)
				""",
				(
					table["table_id"],
					dataset["dataset_id"],
					table["table_name"],
					json.dumps(table["columns"]),
					json.dumps(table["rows"]),
					table.get("display_order", 0),
				),
			):
				counts["dataset_tables"] += 1

		for order, question in enumerate(catalog["questions"], start=1):
			details_explanation = question.get("explanation")
			if question["question_kind"] == "sql":
				details_explanation = question["sql_details"]["solution_explanation"]
			if _insert_if_missing(
				cursor,
				"practice_questions",
				"question_id",
				question["question_id"],
				"""
				INSERT INTO practice_questions (
					question_id, category, question_kind, topic, difficulty,
					title, prompt, explanation, sql_dataset_id, is_active, display_order
				) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, %s)
				""",
				(
					question["question_id"],
					question["category"],
					question["question_kind"],
					question["topic"],
					question.get("difficulty"),
					question["title"],
					question["prompt"],
					details_explanation,
					question.get("sql_dataset_id"),
					order,
				),
			):
				counts["questions"] += 1

			question_kind = question["question_kind"]
			if question_kind == "mcq":
				for option in question["options"]:
					if _insert_if_missing(
						cursor,
						"practice_question_options",
						"option_id",
						option["option_id"],
						"""
						INSERT INTO practice_question_options (
							option_id, question_id, option_key, option_text, is_correct, display_order
						) VALUES (%s, %s, %s, %s, %s, %s)
						""",
						(
							option["option_id"],
							question["question_id"],
							option["option_key"],
							option["option_text"],
							option["is_correct"],
							option.get("display_order", 0),
						),
					):
						counts["options"] += 1
			elif question_kind == "coding":
				coding = question["coding_details"]
				if _insert_if_missing(
					cursor,
					"practice_coding_details",
					"question_id",
					question["question_id"],
					"""
					INSERT INTO practice_coding_details (
						question_id, input_description, output_description,
						constraints_text, starter_code, reference_solution,
						solution_explanation
					) VALUES (%s, %s, %s, %s, %s, %s, %s)
					""",
					(
						question["question_id"],
						coding.get("input_description"),
						coding.get("output_description"),
						coding.get("constraints_text"),
						coding.get("starter_code"),
						coding["reference_solution"],
						coding["solution_explanation"],
					),
				):
					counts["details"] += 1
			elif question_kind == "sql":
				sql_details = question["sql_details"]
				if _insert_if_missing(
					cursor,
					"practice_sql_details",
					"question_id",
					question["question_id"],
					"INSERT INTO practice_sql_details "
					"(question_id, reference_query, solution_explanation) "
					"VALUES (%s, %s, %s)",
					(
						question["question_id"],
						sql_details["reference_query"],
						sql_details["solution_explanation"],
					),
				):
					counts["details"] += 1

			for test_case in question.get("test_cases", []):
				if _insert_if_missing(
					cursor,
					"practice_test_cases",
					"test_case_id",
					test_case["test_case_id"],
					"""
					INSERT INTO practice_test_cases (
						test_case_id, question_id, case_kind, input_payload,
						expected_output, display_order, is_sample, is_hidden
					) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
					""",
					(
						test_case["test_case_id"],
						question["question_id"],
						test_case.get("case_kind", "sample"),
						json.dumps(test_case.get("input_payload"))
						if test_case.get("input_payload") is not None
						else None,
						json.dumps(test_case["expected_output"]),
						test_case.get("display_order", 0),
						test_case.get("is_sample", True),
						test_case.get("is_hidden", False),
					),
				):
					counts["test_cases"] += 1
		connection.commit()
		return counts
	except Exception:
		if transaction_started:
			connection.rollback()
		raise
	finally:
		if cursor is not None:
			cursor.close()
		if owns_connection:
			connection.close()


if __name__ == "__main__":
	print(seed_question_bank())