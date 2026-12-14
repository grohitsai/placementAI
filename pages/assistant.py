import streamlit as st

from backend import chatbot_service


MESSAGES_KEY = "assistant_messages"
NOTICE_KEY = "assistant_notice"
UNAVAILABLE_NOTICE = (
    "AI responses are not configured yet. Your messages are kept only for this "
    "browser session; no AI response was generated."
)
SUGGESTED_QUESTIONS = (
    "How should I prepare for a technical interview?",
    "What should I research before a company placement drive?",
    "Can you help me structure a study plan?",
)


def _submit_message(message: str) -> None:
    message = message.strip()
    if not message:
        return

    st.session_state[MESSAGES_KEY].append({"role": "user", "content": message})
    try:
        with st.spinner("Checking assistant availability..."):
            response = chatbot_service.generate_response(message)
    except chatbot_service.ChatbotUnavailableError:
        st.session_state[NOTICE_KEY] = UNAVAILABLE_NOTICE
    else:
        st.session_state[MESSAGES_KEY].append(
            {"role": "assistant", "content": response}
        )
        st.session_state.pop(NOTICE_KEY, None)


@st.dialog("Clear conversation?")
def _confirm_clear_conversation() -> None:
    st.write("This will remove the messages saved for this browser session.")
    confirm_column, cancel_column = st.columns(2)
    with confirm_column:
        if st.button(
            "Clear conversation",
            type="primary",
            key="confirm_clear_assistant_conversation",
        ):
            st.session_state[MESSAGES_KEY] = []
            st.session_state.pop(NOTICE_KEY, None)
            st.rerun()
    with cancel_column:
        if st.button("Cancel", key="cancel_clear_assistant_conversation"):
            st.rerun()


st.title("AI Assistant")
st.write("Ask about placement preparation, companies, or your study plan.")

st.session_state.setdefault(MESSAGES_KEY, [])
st.session_state.setdefault(NOTICE_KEY, UNAVAILABLE_NOTICE)

if st.session_state[MESSAGES_KEY]:
    if st.button("Clear conversation", key="open_clear_assistant_conversation"):
        _confirm_clear_conversation()

for message in st.session_state[MESSAGES_KEY]:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])

if not st.session_state[MESSAGES_KEY]:
    st.info("Welcome! Start with a placement question or choose a suggestion below.")
    suggestion_columns = st.columns(len(SUGGESTED_QUESTIONS))
    for index, (column, question) in enumerate(
        zip(suggestion_columns, SUGGESTED_QUESTIONS)
    ):
        with column:
            if st.button(
                question,
                key=f"assistant_suggestion_{index}",
                use_container_width=True,
            ):
                _submit_message(question)
                st.rerun()

if st.session_state.get(NOTICE_KEY):
    st.info(st.session_state[NOTICE_KEY])

prompt = st.chat_input(
    "Type a placement-related question...",
    key="assistant_draft",
)
if prompt:
    _submit_message(prompt)
    st.rerun()
