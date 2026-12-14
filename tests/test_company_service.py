import unittest
from unittest.mock import patch

from backend import company_service


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.query = None
        self.closed = False

    def execute(self, query):
        self.query = query

    def fetchall(self):
        return self.rows

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, cursor):
        self.db_cursor = cursor
        self.closed = False

    def cursor(self, **kwargs):
        if kwargs != {"dictionary": True}:
            raise AssertionError("company listing must use a dictionary cursor")
        return self.db_cursor

    def close(self):
        self.closed = True


class GetCompaniesTests(unittest.TestCase):
    def test_company_listing_includes_creation_time_for_recent_sorting(self):
        rows = [{"company_id": 8, "company_name": "Example", "created_at": None}]
        cursor = FakeCursor(rows)
        connection = FakeConnection(cursor)

        with patch.object(
            company_service,
            "get_connection",
            return_value=connection,
        ):
            companies = company_service.get_companies()

        self.assertEqual(companies, rows)
        self.assertIn("created_at", cursor.query)
        self.assertTrue(cursor.closed)
        self.assertTrue(connection.closed)


if __name__ == "__main__":
    unittest.main()
