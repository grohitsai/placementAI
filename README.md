# PlacementAI

```text
PlacementAI/
|
|-- app.py
|
|-- pages/
|   |-- dashboard.py
|   |-- companies.py
|   |-- calendar.py
|   |-- study_planner.py
|   |-- practice.py
|   `-- assistant.py
|
|-- backend/
|   |-- company_service.py
|   |-- document_service.py
|   |-- chatbot_service.py
|   `-- planner_service.py
|
|-- database/
|   |-- mysql_connection.py
|   `-- queries.py
|
|-- ai/
|   |-- embeddings.py
|   |-- rag.py
|   `-- ollama_service.py
|
|-- utils/
|   |-- pdf_extractor.py
|   `-- helpers.py
|
|-- requirements.txt
`-- .env
```

## Run locally

Install the Python dependencies and start the Streamlit app:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

The Companies page is available through Streamlit's page navigation. It supports
adding, viewing, editing, and safely deleting company records from the
configured MySQL database.

The Dashboard page summarizes live company, study-task, and practice records.
Task status changes are saved to MySQL only when selected from the Dashboard.
