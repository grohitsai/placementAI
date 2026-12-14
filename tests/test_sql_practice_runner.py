import unittest

from backend.sql_practice_runner import SQLPracticeError, execute_read_only_query


TABLES = [
	{
		"table_name": "customers",
		"columns": [
			{"name": "customer_id", "type": "INTEGER", "primary_key": True},
			{"name": "name", "type": "TEXT"},
		],
		"rows": [[1, "Ari"], [2, "Sam"]],
	}
]


class SQLPracticeRunnerTests(unittest.TestCase):
	def test_correct_select_matches_expected_columns_and_rows(self):
		result = execute_read_only_query(
			"SELECT name FROM customers ORDER BY customer_id",
			TABLES,
			{"columns": ["name"], "rows": [["Ari"], ["Sam"]]},
		)

		self.assertTrue(result["is_correct"])
		self.assertEqual(result["columns"], ["name"])
		self.assertEqual(result["rows"], [["Ari"], ["Sam"]])

	def test_wrong_answer_is_reported_without_revealing_expected_rows(self):
		result = execute_read_only_query(
			"SELECT name FROM customers WHERE customer_id = 1",
			TABLES,
			{"columns": ["name"], "rows": [["Sam"]]},
		)

		self.assertFalse(result["is_correct"])
		self.assertEqual(result["rows"], [["Ari"]])

	def test_rejects_mutations_ddl_pragmas_and_multiple_statements(self):
		for query in (
			"DELETE FROM customers",
			"UPDATE customers SET name = 'Changed'",
			"CREATE TABLE injected (value TEXT)",
			"PRAGMA table_info(customers)",
			"ATTACH DATABASE ':memory:' AS other",
			"SELECT name FROM customers; SELECT name FROM customers",
			"SELECT load_extension('unsafe')",
		):
			with self.subTest(query=query), self.assertRaises(SQLPracticeError):
				execute_read_only_query(query, TABLES, {"columns": [], "rows": []})

	def test_rejects_query_over_time_limit(self):
		query = (
			"WITH RECURSIVE valueset(value) AS ("
			"SELECT 1 UNION ALL SELECT value + 1 FROM valueset WHERE value < 1000000000) "
			"SELECT SUM(value) FROM valueset"
		)
		with self.assertRaisesRegex(SQLPracticeError, "time limit"):
			execute_read_only_query(
				query,
				TABLES,
				{"columns": ["SUM(value)"], "rows": [[0]]},
				timeout_seconds=0.01,
			)

	def test_limits_output_rows_and_validates_dataset_identifiers(self):
		with self.assertRaisesRegex(SQLPracticeError, "more than 1 rows"):
			execute_read_only_query(
				"SELECT name FROM customers",
				TABLES,
				{"columns": ["name"], "rows": []},
				row_limit=1,
			)
		invalid_tables = [
			{
				"table_name": "customers; DROP TABLE customers",
				"columns": [{"name": "name", "type": "TEXT"}],
				"rows": [],
			}
		]
		with self.assertRaisesRegex(SQLPracticeError, "invalid SQL identifier"):
			execute_read_only_query(
				"SELECT 1",
				invalid_tables,
				{"columns": ["1"], "rows": [[1]]},
			)

	def test_limits_output_bytes(self):
		with self.assertRaisesRegex(SQLPracticeError, "output exceeded"):
			execute_read_only_query(
				"SELECT randomblob(70000)",
				TABLES,
				{"columns": ["randomblob(70000)"], "rows": []},
			)


if __name__ == "__main__":
	unittest.main()