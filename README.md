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

## Company placement PDFs

The Companies page can associate a PDF with a company, extract selectable text,
and use a local Ollama model to propose placement details. Install the configured
model before processing documents:

```powershell
ollama pull qwen2.5:3b
```

Ollama must be running and reachable at `http://localhost:11434` by default. The
model defaults to `qwen2.5:3b`; `OLLAMA_BASE_URL` and `OLLAMA_MODEL` can override
these defaults.
PDF uploads are limited to 10 MB and stored under the ignored `uploads/`
directory. Scanned PDFs without selectable text are not supported. Extracted
values are proposals only: users must select the fields they approve before
company records are updated. Pending review values are kept in the current
Streamlit session; a saved PDF can be processed again if that session ends.
