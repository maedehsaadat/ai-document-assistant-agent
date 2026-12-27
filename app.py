import os
import uuid
import html

import streamlit as st
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage

from app.database import (
    get_connection,
    initialize_database,
    save_document_chunks,
    list_documents,
    save_message,
    get_messages,
    delete_conversation_messages,
    delete_owner_data,
)
from app.documents import extract_and_chunk, build_retriever_from_database
from app.agent import build_agent

load_dotenv()

st.set_page_config(
    page_title="Document Assistant",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="expanded",
)

# -------------------- Custom Design --------------------
st.markdown(
    """
    <style>
    .stApp { background-color: #FFFFFF; color: #1E293B; }
    .block-container { max-width: 1150px; padding-top: 2rem; padding-bottom: 3rem; }
    [data-testid="stSidebar"] { background-color: #F8FAFC; border-right: 1px solid #E2E8F0; }
    [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 { color: #1E293B; }
    .stButton > button {
        background-color: #0D9488; color: white; border: 1px solid #0D9488;
        border-radius: 10px; padding: 0.55rem 1rem; font-weight: 600;
        transition: all 0.2s ease;
    }
    .stButton > button:hover { background-color: #0F766E; color: white; border-color: #0F766E; }
    .stButton > button:disabled { background-color: #99CFC9; color: white; border-color: #99CFC9; }
    [data-testid="stFileUploader"] {
        background-color: #FFFFFF; border: 1px dashed #99CFC9;
        border-radius: 12px; padding: 10px;
    }
    [data-testid="stChatInput"] { border: 1px solid #CBD5E1; border-radius: 14px; background-color: #FFFFFF; }
    [data-testid="stChatInput"] textarea { color: #1E293B; }
    [data-testid="stChatInput"] textarea:focus { border-color: #0D9488; }
    [data-testid="stChatMessage"] {
        background-color: #FFFFFF; border: 1px solid #E2E8F0;
        border-radius: 14px; padding: 1rem; margin-bottom: 12px;
    }
    h1 { color: #0F766E !important; font-weight: 700 !important; }
    h2, h3 { color: #1E293B; }
    .stCaption { color: #64748B; }
    hr { border-color: #E2E8F0; }
    [data-testid="stAlert"] { border-radius: 12px; }
    .document-card {
        background-color: #FFFFFF; border: 1px solid #E2E8F0;
        border-radius: 10px; padding: 10px 12px; margin-bottom: 8px;
        color: #334155; font-size: 14px;
    }
    .document-icon { color: #0D9488; font-weight: 600; }
    .section-label {
        color: #0F766E; font-size: 12px; font-weight: 700;
        letter-spacing: 1px; text-transform: uppercase; margin-bottom: 8px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# -------------------- Configuration --------------------
try:
    cloud_secrets = st.secrets
except Exception:
    cloud_secrets = {}

api_key = (
    os.getenv("OPENROUTER_API_KEY", "").strip()
    or str(cloud_secrets.get("OPENROUTER_API_KEY", "")).strip()
)
model_name = (
    os.getenv("OPENROUTER_MODEL", "").strip()
    or str(cloud_secrets.get("OPENROUTER_MODEL", "openrouter/free")).strip()
)

# Each Streamlit browser session receives its own random owner ID.
# This is session-level separation, not a full account/authentication system.
if "owner_id" not in st.session_state:
    st.session_state.owner_id = str(uuid.uuid4())
if "thread_id" not in st.session_state:
    st.session_state.thread_id = str(uuid.uuid4())
if "uploader_key" not in st.session_state:
    st.session_state.uploader_key = str(uuid.uuid4())
if "agent" not in st.session_state:
    st.session_state.agent = None
if "retriever" not in st.session_state:
    st.session_state.retriever = None
if "confirm_delete_all" not in st.session_state:
    st.session_state.confirm_delete_all = False

if "db_conn" not in st.session_state:
    st.session_state.db_conn = get_connection()
    initialize_database(st.session_state.db_conn)

conn = st.session_state.db_conn
owner_id = st.session_state.owner_id

# -------------------- Sidebar --------------------
with st.sidebar:
    st.markdown(
        """
        <div style="padding: 10px 0 18px 0;">
            <div style="font-size: 25px; font-weight: 750; color: #0F766E;">
                📄 Document Assistant
            </div>
            <div style="font-size: 13px; color: #64748B; margin-top: 5px;">
                Your intelligent document workspace
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.divider()
    st.markdown('<div class="section-label">DOCUMENT LIBRARY</div>', unsafe_allow_html=True)

    supported_extensions = ["pdf", "txt", "docx", "csv", "xlsx", "pptx"]
    uploaded_files = st.file_uploader(
        "Upload your documents",
        type=supported_extensions,
        accept_multiple_files=True,
        help="Supported formats: PDF, TXT, DOCX, CSV, XLSX and PPTX.",
        key=st.session_state.uploader_key,
    )

    if st.button("＋  Index uploaded files", disabled=not uploaded_files, use_container_width=True):
        total_chunks = 0
        successful_files = 0
        failed_files = []
        with st.spinner("Processing documents..."):
            for uploaded in uploaded_files:
                try:
                    chunks = extract_and_chunk(uploaded)
                    if chunks:
                        save_document_chunks(conn, owner_id, uploaded.name, chunks)
                        total_chunks += len(chunks)
                        successful_files += 1
                    else:
                        failed_files.append(f"{uploaded.name}: no readable text found")
                except Exception as exc:
                    failed_files.append(f"{uploaded.name}: {exc}")

        if successful_files:
            st.success(f"{successful_files} file(s) indexed successfully ({total_chunks} text chunks).")
            st.session_state.retriever = build_retriever_from_database(conn, owner_id)
            st.session_state.agent = None
        if failed_files:
            st.warning("Some files could not be indexed:")
            for error in failed_files:
                st.write(f"- {error}")
        if not successful_files and not failed_files:
            st.info("No files were selected for indexing.")

    st.markdown("#### Your documents")
    docs = list_documents(conn, owner_id)
    if docs:
        for doc in docs:
            safe_filename = html.escape(doc["filename"])
            st.markdown(
                '<div class="document-card"><span class="document-icon">📄</span> '
                + safe_filename + "</div>",
                unsafe_allow_html=True,
            )
            st.caption(f'{doc["chunk_count"]} text chunks')
    else:
        st.info("No documents uploaded yet.")

    st.divider()
    st.markdown('<div class="section-label">CONVERSATIONS</div>', unsafe_allow_html=True)

    if st.button("＋  New conversation", use_container_width=True):
        st.session_state.thread_id = str(uuid.uuid4())
        st.session_state.agent = None
        st.rerun()

    if st.button("Clear current conversation", use_container_width=True):
        delete_conversation_messages(conn, owner_id, st.session_state.thread_id)
        st.session_state.thread_id = str(uuid.uuid4())
        st.session_state.agent = None
        st.rerun()

    st.divider()
    st.markdown("#### Privacy")
    st.caption("Delete the documents and conversations stored for this browser session.")
    if st.button("Delete My Data", type="secondary", use_container_width=True):
        st.session_state.confirm_delete_all = True

    if st.session_state.confirm_delete_all:
        st.warning("This permanently deletes your indexed documents, extracted text, conversations and agent checkpoints for this session.")
        confirm_col, cancel_col = st.columns(2)
        with confirm_col:
            if st.button("Confirm delete", type="primary", use_container_width=True):
                delete_owner_data(conn, owner_id)
                st.session_state.thread_id = str(uuid.uuid4())
                st.session_state.agent = None
                st.session_state.retriever = None
                st.session_state.uploader_key = str(uuid.uuid4())
                st.session_state.confirm_delete_all = False
                st.success("Your session data has been deleted.")
                st.rerun()
        with cancel_col:
            if st.button("Cancel", use_container_width=True):
                st.session_state.confirm_delete_all = False
                st.rerun()

# -------------------- API Key Check --------------------
if not api_key:
    st.warning(
        "Please add OPENROUTER_API_KEY to your .env file "
        "or configure it in Streamlit Cloud Secrets."
    )
    st.stop()

# -------------------- Build Retriever and Agent --------------------
if st.session_state.retriever is None:
    st.session_state.retriever = build_retriever_from_database(conn, owner_id)

if st.session_state.agent is None:
    try:
        st.session_state.agent = build_agent(
            conn=conn,
            retriever=st.session_state.retriever,
            api_key=api_key,
            model_name=model_name,
        )
    except Exception as exc:
        st.error(f"Could not initialize the agent: {exc}")
        st.stop()

# -------------------- Main Header --------------------
st.markdown(
    """
    <div style="padding: 10px 0 20px 0;">
        <div style="font-size: 13px; color: #0D9488; font-weight: 700; letter-spacing: 1.5px;">
            AI DOCUMENT WORKSPACE
        </div>
        <h1 style="font-size: 34px; margin: 8px 0 5px 0;">How can I help you?</h1>
        <p style="font-size: 15px; color: #64748B;">
            Ask questions, explore information and get answers from your documents.
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)
st.divider()

# -------------------- Welcome Section --------------------
history = get_messages(conn, owner_id, st.session_state.thread_id)
if not history:
    st.markdown(
        """
        <div style="background: #F0FDFA; border: 1px solid #CCFBF1; border-radius: 14px;
                    padding: 18px; margin: 15px 0 22px 0;">
            <div style="font-size: 18px; font-weight: 650; color: #115E59;">
                Welcome to your document assistant
            </div>
            <div style="font-size: 14px; color: #475569; margin-top: 7px;">
                Upload PDF, TXT, DOCX, CSV, XLSX or PPTX files and ask questions about their content.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    col1, col2 = st.columns(2)
    with col1:
        st.markdown(
            """
            <div style="border:1px solid #E2E8F0; border-radius:12px; padding:15px; margin-bottom:10px;">
                <div style="font-size:22px;">🔎</div>
                <div style="font-weight:650; color:#334155; margin-top:6px;">Find information</div>
                <div style="font-size:13px; color:#64748B; margin-top:4px;">Search through your uploaded documents.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            """
            <div style="border:1px solid #E2E8F0; border-radius:12px; padding:15px; margin-bottom:10px;">
                <div style="font-size:22px;">✨</div>
                <div style="font-weight:650; color:#334155; margin-top:6px;">Get smart answers</div>
                <div style="font-size:13px; color:#64748B; margin-top:4px;">Ask questions and explore your documents.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

# -------------------- Chat History --------------------
for message in history:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

# -------------------- Chat Input and Agent Response --------------------
question = st.chat_input("Ask anything about your documents...")
if question:
    save_message(conn, owner_id, st.session_state.thread_id, "user", question)
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                result = st.session_state.agent.invoke(
                    {"messages": [HumanMessage(content=question)]},
                    config={"configurable": {"thread_id": st.session_state.thread_id}},
                )
                answer_content = result["messages"][-1].content
                if isinstance(answer_content, list):
                    answer = "\n".join(
                        str(part.get("text", part)) if isinstance(part, dict) else str(part)
                        for part in answer_content
                    )
                else:
                    answer = str(answer_content)
                st.markdown(answer)
                save_message(conn, owner_id, st.session_state.thread_id, "assistant", answer)
            except Exception as exc:
                st.error(
                    "The request failed. Check your API key, free-model availability, "
                    "and whether the selected model supports tool calling.\n\n"
                    f"Technical details: {exc}"
                )
