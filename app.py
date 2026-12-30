
import streamlit as st
import sqlite3
import hashlib
import secrets
import os

from groq import Groq
from dotenv import load_dotenv

# ==========================================
# CONFIGURATION
# ==========================================

load_dotenv()

DB_NAME = "smartchat.db"
MODEL_NAME = "openai/gpt-oss-120b"

MAX_TOKENS_PER_REQUEST = 8192
MAX_CONTINUATIONS = 8


def get_secret(key):
    try:
        return st.secrets[key]
    except (KeyError, FileNotFoundError):
        return os.getenv(key)


st.set_page_config(
    page_title="SmartChat AI",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)


# ==========================================
# CUSTOM CSS
# ==========================================

def load_css():
    try:
        with open("styles.css", "r", encoding="utf-8") as file:
            st.markdown(
                f"<style>{file.read()}</style>",
                unsafe_allow_html=True
            )
    except FileNotFoundError:
        st.warning("styles.css not found.")


load_css()


# ==========================================
# DATABASE
# ==========================================

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL COLLATE NOCASE,
                salt TEXT NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS chats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT 'New Chat',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(chat_id) REFERENCES chats(id)
            )
        """)


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt,
        310000
    ).hex()


def register_user(username, password):
    salt = secrets.token_bytes(16)
    password_hash = hash_password(password, salt)

    try:
        with get_db() as conn:
            cursor = conn.execute(
                """
                INSERT INTO users
                (username, salt, password_hash)
                VALUES (?, ?, ?)
                """,
                (username, salt.hex(), password_hash)
            )
            return cursor.lastrowid

    except sqlite3.IntegrityError:
        return None


def authenticate_user(username, password):
    with get_db() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()

    if user is None:
        return None

    salt = bytes.fromhex(user["salt"])
    entered_hash = hash_password(password, salt)

    if secrets.compare_digest(
        entered_hash,
        user["password_hash"]
    ):
        return user["id"]

    return None


def create_chat(user_id):
    with get_db() as conn:
        cursor = conn.execute(
            "INSERT INTO chats (user_id) VALUES (?)",
            (user_id,)
        )
        return cursor.lastrowid


def get_chats(user_id):
    with get_db() as conn:
        return conn.execute(
            """
            SELECT * FROM chats
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,)
        ).fetchall()


def get_messages(chat_id):
    with get_db() as conn:
        return conn.execute(
            """
            SELECT role, content FROM messages
            WHERE chat_id = ?
            ORDER BY id
            """,
            (chat_id,)
        ).fetchall()


def save_message(chat_id, role, content):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO messages
            (chat_id, role, content)
            VALUES (?, ?, ?)
            """,
            (chat_id, role, content)
        )


def update_chat_title(chat_id, title):
    with get_db() as conn:
        conn.execute(
            "UPDATE chats SET title = ? WHERE id = ?",
            (title, chat_id)
        )


# ==========================================
# GROQ AI - SMART RESPONSE GENERATOR
# ==========================================

def generate_complete_response(history):

    system_message = {
        "role": "system",
        "content": (
            "You are SmartChat AI, a helpful, intelligent and "
            "friendly assistant. Behave like a high-quality "
            "general-purpose AI assistant. Give concise answers "
            "for simple questions and detailed explanations when "
            "the question requires them. Use examples, headings, "
            "lists and code when useful. Always aim to finish "
            "sentences, code blocks, lists and tables. Do not "
            "unnecessarily repeat information. If the response "
            "is interrupted by an output limit, continue from "
            "exactly where you stopped when asked."
        )
    }

    conversation = [
        system_message
    ]

    for message in history:
        conversation.append({
            "role": message["role"],
            "content": message["content"]
        })

    answer_parts = []
    finish_reason = None

    for attempt in range(MAX_CONTINUATIONS):

        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=conversation,
            temperature=0.7,
            max_completion_tokens=MAX_TOKENS_PER_REQUEST
        )

        choice = response.choices[0]

        answer_part = choice.message.content or ""
        finish_reason = choice.finish_reason

        if answer_part.strip():
            answer_parts.append(answer_part)

        # Stop when the model has completed its answer.
        if finish_reason != "length":
            break

        # Continue only when the model reports an output limit.
        conversation.append({
            "role": "assistant",
            "content": answer_part
        })

        conversation.append({
            "role": "user",
            "content": (
                "Continue your previous answer from exactly "
                "where it stopped. Do not repeat completed "
                "content. Finish the remaining explanation, "
                "sentence, list, table or code."
            )
        })

    complete_answer = "\n\n".join(answer_parts)

    return complete_answer, finish_reason, len(answer_parts)


# ==========================================
# INITIALIZE
# ==========================================

init_db()

if "user_id" not in st.session_state:
    st.session_state.user_id = None

if "current_chat_id" not in st.session_state:
    st.session_state.current_chat_id = None

if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None


# ==========================================
# BRAND HEADER
# ==========================================

def show_brand():
    st.markdown(
        """
        <div class="brand">✦ SmartChat <span>AI</span></div>
        <div class="subtitle">
            Your ideas deserve an intelligent conversation.
        </div>
        """,
        unsafe_allow_html=True
    )


# ==========================================
# LOGIN AND REGISTRATION
# ==========================================

if st.session_state.user_id is None:

    show_brand()

    st.markdown("## 🤖 Meet your intelligent assistant")

    st.markdown(
        "Ask questions, explore ideas, learn and create. "
        "Your AI conversation starts here."
    )

    col1, col2, col3 = st.columns([1, 2, 1])

    with col2:

        login_tab, register_tab = st.tabs(
            ["🔐 Login", "✨ Create Account"]
        )

        with login_tab:

            st.subheader("Welcome back!")

            st.caption(
                "Sign in to continue your conversations."
            )

            with st.form("login_form"):

                username = st.text_input("Username")

                password = st.text_input(
                    "Password",
                    type="password"
                )

                login_button = st.form_submit_button(
                    "Login to SmartChat",
                    use_container_width=True
                )

                if login_button:

                    user_id = authenticate_user(
                        username.strip(),
                        password
                    )

                    if user_id:

                        st.session_state.user_id = user_id
                        st.session_state.username = username.strip()
                        st.session_state.current_chat_id = None

                        st.rerun()

                    else:
                        st.error(
                            "Incorrect username or password."
                        )

        with register_tab:

            st.subheader("Create your account")

            st.caption(
                "Join SmartChat AI and start exploring."
            )

            with st.form("register_form"):

                new_username = st.text_input(
                    "Choose a username"
                )

                new_password = st.text_input(
                    "Create a password",
                    type="password"
                )

                confirm_password = st.text_input(
                    "Confirm password",
                    type="password"
                )

                register_button = st.form_submit_button(
                    "Create Account",
                    use_container_width=True
                )

                if register_button:

                    username = new_username.strip()

                    if not username or not new_password:
                        st.error("Please complete all fields.")

                    elif len(username) < 3:
                        st.error(
                            "Username needs at least 3 characters."
                        )

                    elif len(new_password) < 8:
                        st.error(
                            "Password needs at least 8 characters."
                        )

                    elif new_password != confirm_password:
                        st.error("Passwords do not match.")

                    else:

                        user_id = register_user(
                            username,
                            new_password
                        )

                        if user_id:

                            st.session_state.user_id = user_id
                            st.session_state.username = username
                            st.session_state.current_chat_id = None

                            st.success("Account created!")
                            st.rerun()

                        else:
                            st.error(
                                "That username already exists."
                            )

    st.stop()


# ==========================================
# LOGGED-IN APPLICATION
# ==========================================

user_id = st.session_state.user_id

username = st.session_state.get(
    "username",
    "User"
)

api_key = get_secret("GROQ_API_KEY")

if not api_key:
    st.error(
        "Groq API key not found. Add GROQ_API_KEY "
        "to your .env file or Streamlit Cloud Secrets."
    )
    st.stop()

client = Groq(api_key=api_key)


# ==========================================
# SIDEBAR
# ==========================================

with st.sidebar:

    show_brand()
    st.divider()

    st.markdown("### 👤 Your Account")
    st.write(f"Hello, **{username}**!")

    if st.button(
        "＋ New Conversation",
        use_container_width=True
    ):
        st.session_state.current_chat_id = create_chat(user_id)
        st.rerun()

    st.divider()

    st.markdown("### 💬 Your Conversations")

    chats = get_chats(user_id)

    if not chats:
        st.caption("Your conversations will appear here.")

    for chat in chats:

        title = chat["title"]

        if len(title) > 27:
            title = title[:27] + "..."

        is_selected = (
            st.session_state.current_chat_id == chat["id"]
        )

        button_label = (
            ("● " if is_selected else "  ") + title
        )

        if st.button(
            button_label,
            key=f"chat_{chat['id']}",
            use_container_width=True
        ):
            st.session_state.current_chat_id = chat["id"]
            st.rerun()

    st.divider()

    st.caption("Powered by Groq AI")

    if st.button(
        "🚪 Logout",
        use_container_width=True
    ):
        st.session_state.user_id = None
        st.session_state.username = None
        st.session_state.current_chat_id = None
        st.rerun()


# ==========================================
# MAIN CHAT AREA
# ==========================================

chats = get_chats(user_id)

valid_chat_ids = [
    chat["id"] for chat in chats
]

if st.session_state.current_chat_id not in valid_chat_ids:

    st.session_state.current_chat_id = (
        chats[0]["id"] if chats else create_chat(user_id)
    )

chat_id = st.session_state.current_chat_id

st.markdown(
    """
    <div style="display:flex; align-items:center; gap:10px;">
        <span style="font-size:1.7rem;">✦</span>
        <span style="font-size:1.35rem; font-weight:750;">
            SmartChat AI
        </span>
    </div>
    <p style="color:#9996b2; margin-top:4px;">
        Your personal space to think, learn and create.
    </p>
    """,
    unsafe_allow_html=True
)

st.divider()


# ==========================================
# CHAT WELCOME SECTION
# ==========================================

messages = get_messages(chat_id)

if not messages:

    st.markdown("## ✨ What can I help you with?")

    st.markdown(
        "Ask anything. Let's figure it out together."
    )

    col1, col2 = st.columns(2)

    with col1:

        if st.button(
            "💻 Explain a coding concept",
            use_container_width=True
        ):
            st.session_state.pending_prompt = (
                "Explain Python programming in simple language."
            )
            st.rerun()

        if st.button(
            "📚 Help me study",
            use_container_width=True
        ):
            st.session_state.pending_prompt = (
                "Help me create a study plan for today."
            )
            st.rerun()

    with col2:

        if st.button(
            "💡 Generate creative ideas",
            use_container_width=True
        ):
            st.session_state.pending_prompt = (
                "Give me some creative project ideas."
            )
            st.rerun()

        if st.button(
            "✍️ Improve my writing",
            use_container_width=True
        ):
            st.session_state.pending_prompt = (
                "Help me write a professional introduction."
            )
            st.rerun()


# ==========================================
# DISPLAY CONVERSATION HISTORY
# ==========================================

for message in messages:

    with st.chat_message(message["role"]):
        st.markdown(message["content"])


# ==========================================
# MESSAGE INPUT AND AI RESPONSE
# ==========================================

prompt = st.session_state.pop(
    "pending_prompt",
    None
)

if not prompt:
    prompt = st.chat_input(
        "Message SmartChat AI...",
        key="chat_input"
    )


if prompt:

    save_message(
        chat_id,
        "user",
        prompt
    )

    if not messages:

        title = " ".join(prompt.split()[:6])
        update_chat_title(chat_id, title)

    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):

        with st.spinner(
            "SmartChat AI is preparing your answer..."
        ):

            try:

                history = get_messages(chat_id)

                answer, finish_reason, parts = (
                    generate_complete_response(history)
                )

                if answer:

                    st.markdown(answer)

                    save_message(
                        chat_id,
                        "assistant",
                        answer
                    )

                    if (
                        finish_reason == "length"
                        and parts >= MAX_CONTINUATIONS
                    ):
                        st.warning(
                            "The continuation limit was reached. "
                            "Some content may remain. Ask SmartChat "
                            "AI to continue from where it stopped."
                        )

                else:
                    st.error(
                        "The AI returned an empty response. "
                        "Please try again."
                    )

            except Exception as error:

                st.error(
                    f"AI response failed: {error}"
                )
