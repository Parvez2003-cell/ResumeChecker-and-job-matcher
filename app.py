import streamlit as st
import sqlite3
import hashlib
from io import BytesIO
from PyPDF2 import PdfReader
import docx
import plotly.graph_objects as go
import re
import datetime

# ---- Optional dependencies (PDF + chart image export) ----
try:
    from reportlab.lib.pagesizes import letter
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet
    HAS_REPORTLAB = True
except Exception:
    HAS_REPORTLAB = False

try:
    import kaleido  # required by plotly for to_image/write_image
    HAS_KALEIDO = True
except Exception:
    HAS_KALEIDO = False

# ----------------------------
# Database helpers
# ----------------------------
def get_connection():
    return sqlite3.connect("users.db")

def create_tables():
    conn = get_connection()
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, password TEXT)")
    c.execute("""
      CREATE TABLE IF NOT EXISTS history(
        username TEXT,
        upload_time TEXT,
        summary TEXT
      )
    """)
    conn.commit()
    conn.close()

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def add_user(username: str, password: str):
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users(username, password) VALUES (?, ?)",
              (username, hash_password(password)))
    conn.commit()
    conn.close()

def authenticate_user(username: str, password: str) -> bool:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT password FROM users WHERE username=?", (username,))
    row = c.fetchone()
    conn.close()
    return bool(row) and row[0] == hash_password(password)

def save_history(username, summary):
    conn = get_connection()
    c = conn.cursor()
    c.execute("INSERT INTO history(username, upload_time, summary) VALUES (?, ?, ?)",
              (username, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), summary))
    conn.commit()
    conn.close()

def load_history(username):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT upload_time, summary FROM history WHERE username=? ORDER BY upload_time DESC", (username,))
    rows = c.fetchall()
    conn.close()
    return rows

# ----------------------------
# Resume Parsing
# ----------------------------
def extract_text_from_pdf_bytes(b: bytes) -> str:
    try:
        reader = PdfReader(BytesIO(b))
        text = "".join([(page.extract_text() or "") + "\n" for page in reader.pages])
        return text
    except Exception:
        return ""

def extract_text_from_docx_bytes(b: bytes) -> str:
    try:
        doc = docx.Document(BytesIO(b))
        return "\n".join([p.text for p in doc.paragraphs])
    except Exception:
        return ""

def parse_resume(uploaded_file) -> str:
    if uploaded_file is None:
        return ""
    content = uploaded_file.read()
    name = uploaded_file.name.lower()
    if name.endswith(".pdf"):
        return extract_text_from_pdf_bytes(content)
    elif name.endswith(".docx"):
        return extract_text_from_docx_bytes(content)
    else:
        try:
            return content.decode("utf-8", errors="ignore")
        except Exception:
            return ""

# ----------------------------
# Analysis
# ----------------------------
def generate_summary(text: str) -> str:
    return f"This resume contains about {len(text)} characters and {len(text.split())} words."

def extract_skills_with_levels(text: str, all_skills):
    skills_found = {}
    low = text.lower()
    for skill in all_skills:
        # exact word/phrase count (case-insensitive)
        count = len(re.findall(re.escape(skill.lower()), low))
        skills_found[skill] = min(count, 5)  # cap at 5
    return skills_found

def job_fit_recommendations(skills_with_levels) -> dict:
    roles = {
        "Data Science / ML": ["Python", "SQL"],
        "Backend Development": ["Java", "C++"],
        "Frontend Development": ["React", "JavaScript"],
        "Cloud / DevOps": ["AWS", "Docker"]
    }
    recs = {}
    for role, req in roles.items():
        score = sum(skills_with_levels.get(s, 0) for s in req)
        recs[role] = min(int((score / (len(req) * 5)) * 100), 100)
    return recs

# ----------------------------
# Charts
# ----------------------------
def plot_radar_chart(skills_with_levels):
    categories = list(skills_with_levels.keys())
    values = list(skills_with_levels.values())
    values_closed = values + [values[0]] if values else [0]
    theta_closed = categories + [categories[0]] if categories else ["Skills"]

    fig = go.Figure(data=go.Scatterpolar(
        r=values_closed,
        theta=theta_closed,
        fill="toself",
        name="Skill Levels"
    ))
    fig.update_layout(polar=dict(radialaxis=dict(visible=True, range=[0, 5])), showlegend=False)
    return fig

def plot_bar_chart(skills_with_levels):
    fig = go.Figure(data=[go.Bar(
        x=list(skills_with_levels.keys()),
        y=list(skills_with_levels.values())
    )])
    fig.update_layout(title="Skill Levels (0–5)", yaxis=dict(range=[0, 5]))
    return fig

# ----------------------------
# PDF (optional if reportlab+kaleido present)
# ----------------------------
def create_pdf(summary, skills_with_levels, recommendations, radar_fig=None, bar_fig=None):
    if not HAS_REPORTLAB:
        return None  # gracefully skip if reportlab not installed

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()

    elements.append(Paragraph("Resume Analysis Report", styles['Title']))
    elements.append(Spacer(1, 12))

    elements.append(Paragraph("Summary", styles['Heading2']))
    elements.append(Paragraph(summary, styles['Normal']))
    elements.append(Spacer(1, 12))

    elements.append(Paragraph("Extracted Skills (0–5)", styles['Heading2']))
    data = [["Skill", "Level"]] + [[k, str(v)] for k, v in skills_with_levels.items()]
    table = Table(data, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(table)
    elements.append(Spacer(1, 12))

    elements.append(Paragraph("Job Role Recommendations", styles['Heading2']))
    for role, score in recommendations.items():
        elements.append(Paragraph(f"{role}: {score}%", styles['Normal']))
    elements.append(Spacer(1, 12))

    # Embed charts if kaleido is available
    if HAS_KALEIDO and radar_fig is not None:
        radar_img = BytesIO()
        radar_fig.write_image(radar_img, format="png")
        radar_img.seek(0)
        elements.append(Paragraph("Radar Chart", styles['Heading2']))
        elements.append(Image(radar_img, width=400, height=380))
        elements.append(Spacer(1, 12))
    if HAS_KALEIDO and bar_fig is not None:
        bar_img = BytesIO()
        bar_fig.write_image(bar_img, format="png")
        bar_img.seek(0)
        elements.append(Paragraph("Bar Chart", styles['Heading2']))
        elements.append(Image(bar_img, width=400, height=300))

    doc.build(elements)
    buffer.seek(0)
    return buffer

# ----------------------------
# Streamlit App
# ----------------------------
def main():
    st.set_page_config(page_title="Resume Parser + Job Matcher", page_icon="📄", layout="wide")
    st.title("📄 Resume Parser + Job Matcher")

    # Session
    if "logged_in" not in st.session_state:
        st.session_state.logged_in = False
        st.session_state.username = ""

    create_tables()

    if st.session_state.logged_in:
        st.success(f"✅ Logged in as {st.session_state.username}")
        if st.button("Logout"):
            st.session_state.logged_in = False
            st.session_state.username = ""
            st.rerun()

        uploaded_file = st.file_uploader("📂 Upload your resume", type=["pdf", "docx", "txt"])

        st.markdown("""
            <style>
            div.stButton > button:first-child { background-color:#1E90FF; color:white; }
            </style>
        """, unsafe_allow_html=True)

        if st.button("Analyze Resume"):
            if uploaded_file:
                with st.spinner("⏳ Analyzing your resume... Please wait..."):
                    text = parse_resume(uploaded_file)
                    all_skills = ["Python", "Java", "C++", "SQL",
                                  "JavaScript", "React", "Node.js", "AWS", "Docker"]
                    skills_with_levels = extract_skills_with_levels(text, all_skills)
                    summary = generate_summary(text)
                    recommendations = job_fit_recommendations(skills_with_levels)
                    save_history(st.session_state.username, summary)

                st.success("✅ Analysis complete!")
                st.subheader("📄 Summary")
                st.info(summary)

                st.subheader("🛠 Skills Extracted with Levels (0–5)")
                st.json(skills_with_levels)

                cols = st.columns(2)
                with cols[0]:
                    st.subheader("📊 Skill Radar Chart")
                    radar_fig = plot_radar_chart(skills_with_levels)
                    st.plotly_chart(radar_fig, use_container_width=True)
                with cols[1]:
                    st.subheader("📊 Skill Bar Chart")
                    bar_fig = plot_bar_chart(skills_with_levels)
                    st.plotly_chart(bar_fig, use_container_width=True)

                st.subheader("💼 Job Role Recommendations")
                for role, score in recommendations.items():
                    st.write(f"{role}** → {score}% match")

                # ---- PDF download (graceful if deps missing) ----
                pdf_buffer = create_pdf(summary, skills_with_levels, recommendations, radar_fig, bar_fig)
                if pdf_buffer is not None:
                    st.download_button(
                        label="📥 Download Analysis Report (PDF)",
                        data=pdf_buffer,
                        file_name="resume_analysis_report.pdf",
                        mime="application/pdf"
                    )
                else:
                    st.warning(
                        "PDF export is disabled because required packages are missing.\n\n"
                        "To enable *PDF with embedded charts*, install:\n\n"
                        "Windows (recommended):\n"
                        "\npy -m pip install reportlab kaleido\n\n"
                        "Or:\n"
                        "\npip install reportlab kaleido\n"
                    )
            else:
                st.warning("⚠ Please upload a resume first.")

        st.subheader("📜 Your Past Resume Uploads")
        history = load_history(st.session_state.username)
        if history:
            for when, summ in history:
                st.write(f"📅 {when} — {summ}")
        else:
            st.info("No past uploads yet.")

    else:
        menu = ["Login", "SignUp"]
        choice = st.sidebar.selectbox("Menu", menu)

        if choice == "SignUp":
            st.subheader("Create New Account")
            new_user = st.text_input("Username")
            new_password = st.text_input("Password", type="password")
            if st.button("SignUp"):
                add_user(new_user, new_password)
                st.success("Account created! Go to Login Menu.")

        else:
            st.subheader("Login")
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            if st.button("Login"):
                if authenticate_user(username, password):
                    st.session_state.logged_in = True
                    st.session_state.username = username
                    st.rerun()
                else:
                    st.error("Incorrect Username/Password")

if __name__ == "__main__":
    main()