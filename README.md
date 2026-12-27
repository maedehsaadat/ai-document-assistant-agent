# AI Document Assistant Agent

A lightweight document Q&A agent built with Python, LangChain, LangGraph, OpenRouter, SQLite, BM25, and Streamlit.

## 🚀 Live Demo

**Try the application:** [Open AI Document Assistant Agent](https://ai-document-assistant-agent-bo7ahq6zidj97o6wd2oiyu.streamlit.app/)



## Features

- Upload and process multiple document formats:
  - PDF
  - TXT
  - DOCX
  - CSV
  - XLSX
  - PPTX
- Extract text and split documents into searchable chunks.
- Store document metadata and extracted chunks in SQLite.
- Retrieve relevant information using BM25 (no local embedding model or GPU required).
- LangGraph ReAct agent that selects between document search and calculator tools.
- Persistent LangGraph checkpoints using SQLite.
- Persistent chat history.
- Streamlit-based interactive user interface.

## Requirements

- Python 3.10+
- OpenRouter API key
- Internet connection for model calls

## Windows Setup (PowerShell)

Open the project folder in VS Code and run:

```powershell
py -m pip install -r requirements.txt
copy .env.example .env
notepad .env
```

Add your OpenRouter API key to `.env`:

```env
OPENROUTER_API_KEY=your_real_key
OPENROUTER_MODEL=openrouter/free
```

Never upload `.env` or your API key to GitHub.

Run the application:

```powershell
py -m streamlit run app.py
```

Open the local URL printed by Streamlit, usually http://localhost:8501.

## First Manual Test

1. Upload one or more supported documents.
2. Click **Index uploaded files**.
3. Ask questions about the uploaded documents.
4. Test the calculator with: `Use the calculator to calculate 1250 divided by 5.`
5. Refresh the browser and check whether indexed documents and chat history persist in SQLite.
6. Ask a follow-up question in the same conversation.

## Automated Tests

Install pytest if needed:

```powershell
py -m pip install pytest
py -m pytest -q
```

## SQLite Database

The database is created automatically at `data/assistant.db`.

Tables:

- `documents`: uploaded document names and timestamps
- `document_chunks`: extracted text chunks and page metadata
- `conversations`: conversation/thread identifiers
- `messages`: user and assistant messages
- LangGraph checkpoint tables: created by `SqliteSaver.setup()`

The BM25 search index is rebuilt from SQLite chunks when the app starts. This avoids requiring a separate vector database or local embedding model.

## Notes and Limitations

- `openrouter/free` is a model router, not one fixed model. Availability and tool-calling support can vary. If tool calling fails, select a currently available free OpenRouter model that explicitly supports tool calling and update `OPENROUTER_MODEL`.
- BM25 is lexical keyword retrieval, not semantic vector search.
- Scanned PDFs without selectable text are not OCR-processed.
- SQLite and BM25 are suitable for a small local portfolio project, not a high-traffic production service.
- Relevant document text is sent to the model provider when answering questions. Do not upload sensitive files unless you are comfortable with that.
- Chat history and graph checkpoints persist in SQLite. The current conversation ID is retained in Streamlit session state.
