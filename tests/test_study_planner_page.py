import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from mysql.connector import Error as MySQLError
from streamlit.testing.v1 import AppTest


TODAY = date.today()


def study_plan(plan_id=1, **overrides):
	plan = {
		"plan_id": plan_id,
		"company_id": None,
		"plan_name": "General preparation",
		"plan_type": "General",
		"start_date": None,
		"end_date": None,
		"created_at": None,
		"company_name": None,
		"total_tasks": 1,
		"completed_tasks": 0,
		"pending_tasks": 1,
		"progress_percent": 0,
	}
	plan.update(overrides)
	return plan


def study_task(task_id=10, **overrides):
	task = {
		"task_id": task_id,
		"plan_id": 1,
		"task_title": "Review arrays",
		"topic": "DSA",
		"task_date": TODAY,
		"status": "Pending",
		"created_at": None,
	}
	task.update(overrides)
	return task


class StudyPlannerPageTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.app_path = str(Path(__file__).resolve().parents[1] / "app.py")

	def run_page(self):
		class Connection:
			def close(self):
				pass

		with patch(
			"database.mysql_connection.get_connection",
			return_value=Connection(),
		):
			app = AppTest.from_file(self.app_path).run(timeout=10)
			return app.switch_page("pages/study_planner.py").run(timeout=10)

	def patch_data(self, plans=None, tasks=None):
		return (
			patch(
				"backend.planner_service.get_study_plans",
				return_value=list(plans or []),
			),
			patch(
				"backend.planner_service.get_company_options",
				return_value=[{"company_id": 2, "company_name": "Acme"}],
			),
			patch(
				"backend.planner_service.get_plan_tasks",
				return_value=list(tasks or []),
			),
		)

	def test_empty_database_shows_zero_metrics_and_empty_states(self):
		patches = self.patch_data()
		with patches[0], patches[1], patches[2]:
			page = self.run_page()

		self.assertEqual(len(page.exception), 0)
		metrics = {metric.label: str(metric.value) for metric in page.metric}
		self.assertEqual(metrics["Preparation progress"], "0%")
		self.assertEqual(metrics["Study plans"], "0")
		self.assertEqual(metrics["Total tasks"], "0")
		self.assertEqual(metrics["Completed"], "0")
		self.assertEqual(metrics["Pending"], "0")
		self.assertTrue(any("No general study plans" in item.value for item in page.info))
		self.assertTrue(
			any("No company-specific study plans" in item.value for item in page.info)
		)
		self.assertTrue(any(button.key == "open_create_study_plan" for button in page.button))

	def test_create_plan_dialog_only_shows_company_picker_for_company_plans(self):
		patches = self.patch_data()
		with patches[0], patches[1], patches[2]:
			page = self.run_page()
			page.button(key="open_create_study_plan").click()
			page.run(timeout=10)
			self.assertEqual(len(page.exception), 0)
			self.assertTrue(any(radio.label == "Plan type" for radio in page.radio))
			self.assertFalse(any(selectbox.label == "Company" for selectbox in page.selectbox))

			page.radio[-1].set_value("Company-specific")
			page.run(timeout=10)

		self.assertEqual(len(page.exception), 0)
		self.assertTrue(any(selectbox.label == "Company" for selectbox in page.selectbox))

	def test_plan_sections_metrics_and_tasks_render_from_service_data(self):
		plans = [
			study_plan(
				1,
				total_tasks=2,
				completed_tasks=1,
				pending_tasks=1,
				progress_percent=50,
			),
			study_plan(
				2,
				company_id=2,
				plan_name="Acme interviews",
				plan_type="Company-specific",
				company_name="Acme",
				total_tasks=0,
				completed_tasks=0,
				pending_tasks=0,
				progress_percent=0,
			),
		]
		patches = self.patch_data(plans, [study_task()])
		with patches[0], patches[1], patches[2]:
			page = self.run_page()

		self.assertEqual(len(page.exception), 0)
		metrics = {metric.label: str(metric.value) for metric in page.metric[:5]}
		self.assertEqual(metrics["Preparation progress"], "50%")
		self.assertEqual(metrics["Study plans"], "2")
		self.assertEqual(metrics["Total tasks"], "2")
		self.assertEqual(metrics["Completed"], "1")
		self.assertEqual(metrics["Pending"], "1")
		self.assertEqual(len(page.dataframe), 3)
		self.assertTrue(any(button.key == "toggle_task_status_10" for button in page.button))
		self.assertTrue(any(button.label == "Edit plan" for button in page.button))
		self.assertTrue(any(button.label == "Delete plan" for button in page.button))

	def test_mark_completed_updates_service_and_refreshes_page(self):
		patches = self.patch_data([study_plan()], [study_task()])
		with patches[0], patches[1], patches[2], patch(
			"backend.planner_service.update_study_task_status"
		) as update_status:
			page = self.run_page()
			page.button(key="toggle_task_status_10").click()
			page.run(timeout=10)

		update_status.assert_called_once_with(10, "Completed")
		self.assertEqual(len(page.exception), 0)

	def test_plan_delete_dialog_explains_foreign_key_cascade(self):
		plan = study_plan(total_tasks=3)
		patches = self.patch_data([plan], [study_task()])
		with patches[0], patches[1], patches[2]:
			page = self.run_page()
			page.button(key="delete_study_plan_1").click()
			page.run(timeout=10)

		self.assertTrue(
			any("foreign-key cascade" in item.value for item in page.markdown)
		)
		self.assertTrue(
			any(button.key == "confirm_delete_study_plan_1" for button in page.button)
		)

	def test_database_failure_shows_friendly_error(self):
		with patch(
			"backend.planner_service.get_study_plans",
			side_effect=MySQLError("sensitive connection detail"),
		), patch(
			"backend.planner_service.get_company_options",
			return_value=[],
		):
			page = self.run_page()

		self.assertEqual(len(page.exception), 0)
		self.assertTrue(
			any("Could not load study planner data" in item.value for item in page.error)
		)
		self.assertFalse(
			any("sensitive connection detail" in item.value for item in page.error)
		)


if __name__ == "__main__":
	unittest.main()