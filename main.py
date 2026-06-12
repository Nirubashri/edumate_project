from urllib import response
from flask import *
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
import os
import google.generativeai as genai 
genai.configure(api_key="AIzaSyBzZSLURTzSD_o1bPrSdi4j5mXuihqX0qM") 
model = genai.GenerativeModel("gemini-2.5-flash")
from datetime import datetime, timedelta
import math

app = Flask(__name__)
app.secret_key = "supersecretkey"
DB_FILE = "users.db"



# --- Serve index.html after login ---
@app.route('/')
def home():
    return render_template("index.html")

@app.route('/chatbot')
def chatbot():
    if 'user_id' not in session:
        return redirect('/login')
    return render_template('chatbot.html', name=session['user_name'], role=session['role'])

# --- Register ---
@app.route('/register', methods=['POST'])
def register():
    data = request.json
    name = data.get('name')
    mobile = data.get('mobile')
    email = data.get('email')
    password = generate_password_hash(data.get('password'))
    role = data.get('role', 'user')

    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO users (name, mobile, email, password, role) VALUES (?, ?, ?, ?, ?)",
                       (name, mobile, email, password, role))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({'status': 'error', 'message': 'Email already exists'}), 400
    conn.close()
    return jsonify({'status': 'success'})


# --- Login ---
@app.route('/login', methods=['POST'])
def login():
    data = request.json
    email = data.get('email')
    password = data.get('password')

    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE email=?", (email,))
    user = cursor.fetchone()
    
    today = datetime.today().strftime("%Y-%m-%d")
    
    # Count topics with studydate <= today
    cursor.execute("""
        SELECT COUNT(*)
        FROM usertopics u
        JOIN topics t ON u.topicid = t.id
        JOIN subject s ON s.id = t.suid
        WHERE u.user_id = ? AND u.studydate <= ? and status='pending'
    """, (user[0], today))

    count = cursor.fetchone()[0]
    conn.close()

    if user and check_password_hash(user[4], password):
        session['user_id'] = user[0]
        session['user_name'] = user[1]
        session['role'] = user[5]
        session["count"]=count
        return jsonify({'status': 'success', 'redirect': '/chatbot'})
    else:
        return jsonify({'status': 'error', 'message': 'Invalid credentials'}), 401
def calculate_streak(user_id):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    
    cur.execute("""
        SELECT DISTINCT DATE(studydate)
        FROM usertopics
        WHERE user_id=? AND status='completed'
        ORDER BY studydate DESC
    """, (user_id,))
    dates = [datetime.strptime(row[0], "%Y-%m-%d").date() for row in cur.fetchall()]
    conn.close()

    if not dates:
        return 0

    today = datetime.today().date()
    streak = 0
    current_date = today

    for d in dates:
        if d == current_date:
            streak += 1
            current_date -= timedelta(days=1)
        elif d == current_date - timedelta(days=1):
            # keep going
            current_date -= timedelta(days=1)
            streak += 1
        else:
            break

    return streak
@app.route('/dashboard')
def dashboard():
    if "user_id" not in session:
        return redirect('/login')

    user_id = session["user_id"]
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()

    # --- Get user name ---
    
    user_name = session["user_name"]
    current_time = datetime.now()

    # --- Count total & completed topics ---
    cursor.execute("SELECT COUNT(*) FROM usertopics WHERE user_id=?", (user_id,))
    total_topics = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM usertopics WHERE user_id=? AND status='completed'", (user_id,))
    completed_topics = cursor.fetchone()[0]

    # --- Today's study sessions ---
    today = datetime.today().strftime("%Y-%m-%d")
    cursor.execute("""
        SELECT t.topic, t.youtube, u.status,u.hours,u.id,t.id,s.subject,s.stage
        FROM usertopics u
        JOIN topics t ON u.topicid = t.id
        join subject s on s.id=t.suid
        WHERE u.user_id=? AND u.studydate=?
        ORDER BY t.topic
    """, (user_id, today))
    sessions = cursor.fetchall()
    # Get all subjects
    cursor.execute("""
    SELECT id, subject, stage 
    FROM subject 
    WHERE id IN (
        SELECT suid 
        FROM topics 
        WHERE id IN (
            SELECT topicid 
            FROM usertopics 
            WHERE user_id = ?
        )
    )
""", (session["user_id"],))
    subjects = cursor.fetchall()
    print(subjects)

    goals = []

    for sid, subject_name, stage in subjects:
        # Get topics under this subject
        cursor.execute("""
            SELECT t.id, t.topic, 
                   COALESCE(ut.status, 'pending') as status
            FROM topics t
            LEFT JOIN usertopics ut ON t.id = ut.topicid AND ut.user_id = ?
            WHERE t.suid = ?
        """, (user_id, sid))
        topics = cursor.fetchall()

        total_topics = len(topics)
        completed = sum(1 for t in topics if t[2] == 'completed')
        progress = int((completed / total_topics) * 100) if total_topics > 0 else 0

        goals.append({
            "subject": subject_name,
            "stage": stage,
            "topics": [{"name": t[1], "status": t[2]} for t in topics],
            "completed": completed,
            "total": total_topics,
            "progress": progress
        })
    print(goals)

    conn.close()

    # --- XP & Level ---
    XP_PER_TOPIC = 100
    total_xp = completed_topics * XP_PER_TOPIC
    current_level = total_xp // 1000 + 1
    next_level_xp = current_level * 1000
    progress = math.floor((total_xp / next_level_xp) * 100) if next_level_xp else 0

    # --- Current streak ---
    streak_days = calculate_streak(user_id)

    # --- Time-based greeting ---
    hour = datetime.now().hour
    if 5 <= hour < 12:
        greeting = "Good Morning"
    elif 12 <= hour < 17:
        greeting = "Good Afternoon"
    else:
        greeting = "Good Evening"

    return render_template(
        "timetable.html",
        show_dashboard=True,
        user_name=user_name,
        total_topics=total_topics,
        completed_topics=completed_topics,
        total_xp=total_xp,
        next_level_xp=next_level_xp,
        current_level=current_level,
        progress=progress,
        streak_days=streak_days,
        greeting=greeting,
        today_sessions=len(sessions),
        sessions=sessions,
        current_time=current_time,
        goals=goals
    )

# --- Logout ---
@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

chat_state = {}  # store user chat flow

import json
@app.route('/chat', methods=['POST'])
def chat():
    user_msg = request.json.get('message', '').strip()
    user_id = session.get('user_id')
    total_hours=0

    # initialize chat state for user if not present
    if user_id not in chat_state:
        chat_state[user_id] = {"step": 0}

    state = chat_state[user_id]
    

    # 🧩 STEP 0 → First message trigger (start)
    if user_msg.lower() in ["start", "hi", "hello","start again"] or state["step"] == 0:
        state["step"] = 1
        return jsonify({
            "reply": "👋 Hi, this is Edumate chatbot. Kindly tell me which subject you need help with."
        })

    # 🧠 STEP 1 → Get Subject
    if state["step"] == 1:
        state["subject"] = user_msg
        state["step"] = 2
        return jsonify({
            "reply": f"Great! You chose <b>{user_msg}</b>. Please select your learning stage:",
            "options": ["Beginner", "Intermediate", "Expert"]
        })

    
    # 🎓 STEP 2 — Get Stage & Ask Gemini for Topics
    elif state["step"] == 2:
        subject = state["subject"]
        stage = user_msg
        state["stage"] = stage
        print(subject, stage)

        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()

        # ✅ Check if we already have topics for this subject+stage+user
        x="SELECT * from subject where subject='%s' AND stage='%s'"%( subject.lower(), stage)
        print(x)
        cur.execute(
            x
        )
        existing = cur.fetchone()
        if existing:
            # --- Already available: reuse ---
            print(f"Reusing existing plan for {subject} ({stage})")
            cur.execute(
            "SELECT topic,hours,youtube from topics where suid=(SELECT id from subject where subject=? AND stage=?)",
            ( subject, stage)
            )
            e = cur.fetchall()

            table_html = "<table class='min-w-full border border-gray-300 mt-3'><tr class='bg-gray-200'><th class='border px-3 py-1'>Topic</th><th class='border px-3 py-1'>Hours</th><th class='border px-3 py-1'>YouTube</th></tr>"
            for topic, hrs, yt in e:
                total_hours += hrs
                table_html += f"<tr><td class='border px-3 py-1'>{topic}</td><td class='border px-3 py-1 text-center'>{hrs}</td><td class='border px-3 py-1'><a href='{yt}' target='_blank' class='text-indigo-600 underline'>Watch</a></td></tr>"
            table_html += "</table>"

            reply = f"<b>📚 Study Plan for {subject} ({stage})</b><br>Total Hours: <b>{total_hours}</b><br>{table_html}<br><br>Now tell me:<br><b>How many hours you can spend for Daily Study? Eg 2 hours</b>"
            state["step"] = 3
            return jsonify({"reply": reply})

        # --- No existing plan → generate new one using Gemini ---
        prompt = f"""
        Suggest a structured learning plan for {subject} ({stage} level).
        Return JSON in this exact format:
        {{
            "topics": [
            {{"topic": "Topic Name", "hours": 2, "youtube": "https://..."}},
            ...
            ],
            "total_hours": number
        }}
        """
        import re
        import json
        try:
            response = model.generate_content(prompt)
            text = response.text.strip()
            # --- Extract JSON safely ---
            start = text.find("{")
            end = text.rfind("}")
            if start == -1 or end == -1:
                raise ValueError("No valid JSON found in Gemini response")

            json_str = text[start:end + 1]
            json_str = re.sub(r"```json|```", "", json_str).strip()
            json_data = json.loads(json_str)

            topics = json_data.get("topics", [])
            total_hours = json_data.get("total_hours", 0)

            # --- Save topics in DB ---
            conn = sqlite3.connect(DB_FILE)
            cur = conn.cursor()

            # Get next subject id
            cur.execute("SELECT IFNULL(MAX(id), 0) FROM subject")
            subject_id = cur.fetchone()[0] + 1

            # Insert subject record
            cur.execute(
                "INSERT INTO subject (id, subject, stage) VALUES (?, ?, ?)",
                (subject_id, subject, stage)
            )

            # Insert topics for this subject
            cur.execute("SELECT IFNULL(MAX(id), 0) FROM topics")
            next_topic_id = cur.fetchone()[0] + 1

            for t in topics:
                cur.execute(
                    "INSERT INTO topics (id, suid, topic, hours, youtube) VALUES (?, ?, ?, ?, ?)",
                    (next_topic_id, subject_id, t["topic"], t["hours"], t["youtube"])
                )
                next_topic_id += 1

            conn.commit()
            conn.close()

            # --- Build HTML table ---
            table_html = """
            <table class='min-w-full border border-gray-300 mt-3'>
                <tr class='bg-gray-200'>
                    <th class='border px-3 py-1'>Topic</th>
                    <th class='border px-3 py-1'>Hours</th>
                    <th class='border px-3 py-1'>YouTube</th>
                </tr>
            """
            for t in topics:
                table_html += f"""
                <tr>
                    <td class='border px-3 py-1'>{t['topic']}</td>
                    <td class='border px-3 py-1 text-center'>{t['hours']}</td>
                    <td class='border px-3 py-1'>
                        <a href='{t['youtube']}' target='_blank' class='text-indigo-600 underline'>Watch</a>
                    </td>
                </tr>
                """
            table_html += "</table>"

            # --- Bot reply ---
            reply = (
                f"<b>📚 Study Plan for {subject} ({stage})</b><br>"
                f"Total Hours: <b>{total_hours}</b><br>{table_html}"
                "<br><br>Now tell me:<br><b>How many hours you can spend for Daily Study? Eg 2 hours</b>"
            )

        except Exception as e:
            reply = f"⚠️ Error parsing Gemini response: {e}"

        state["step"] = 3
        return jsonify({"reply": reply})

    # 🗓 STEP 3 → After JSON shown
    elif state["step"] == 3:
        subject = state["subject"]
        stage = state["stage"]
        data=int(user_msg.split(" ")[0])
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        cur.execute(
        "SELECT topic,hours,youtube from topics where suid=(SELECT id from subject where subject=? AND stage=?)",
        ( subject, stage)
        )
        e = cur.fetchall()
        total_hours=0   
        for topic, hrs, yt in e:
            total_hours += hrs
        totaldays=total_hours/data
        totaldays=round(totaldays)
        state["step"] = 4
        state["daily"] = data
        state["totalhours"] = total_hours
        return jsonify({"reply": f"You can complete the study plan in {totaldays} days.Do you want any day break in a week? If yes, how many days? mention day & give start date as well example-yes,monday,sunday,2023-10-01"})
    elif state["step"] == 4:
        print(state,user_msg)
        state["step"] = 5
        msg_parts = [m.strip().lower() for m in user_msg.split(",")]
        # Extract skip days and start date
        skip_days = []
        start_date_str = msg_parts[-1]  # last part is date
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date()

        if len(msg_parts) > 2:
            skip_days = msg_parts[1:-1]
            # If "no" is given → clear skip list
            if "no" in msg_parts[0]:
                skip_days = []

        daily_hours = state["daily"]
        total_hours = state["totalhours"]

        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()

        # fetch topics for the subject
        cur.execute("""
            SELECT id,hours from topics where suid=(SELECT id from subject where subject=? AND stage=?)
        """, (state["subject"], state["stage"]))
        topics = cur.fetchall()
        print(topics)

        if not topics:
            conn.close()
            return "No topics found for this subject."

        total_days = math.ceil(total_hours / daily_hours)
        current_date = start_date
        topic_idx = 0
        topic_remaining = topics[topic_idx][1]

        for _ in range(total_days):
            # skip specified weekdays
            while current_date.strftime("%A").lower() in skip_days:
                current_date += timedelta(days=1)

            hours_left = daily_hours
            while hours_left > 0 and topic_idx < len(topics):
                topic_id, topic_hours = topics[topic_idx]
                allocate = min(topic_remaining, hours_left)

                cur.execute("""
                    INSERT INTO usertopics (user_id, topicid, studydate, hours)
                    VALUES (?, ?, ?, ?)
                """, (user_id, topic_id, current_date, allocate))

                topic_remaining -= allocate
                hours_left -= allocate

                if topic_remaining == 0:
                    topic_idx += 1
                    if topic_idx < len(topics):
                        topic_remaining = topics[topic_idx][1]

            current_date += timedelta(days=1)

            if topic_idx >= len(topics):
                break

        conn.commit()
        conn.close()
        skip_text = ", ".join([d.capitalize() for d in skip_days]) if skip_days else "No skipped days"
        state["step"] = 0
        return jsonify({"reply": f"✅ Study plan generated successfully starting from {start_date}, skipping: {skip_text}. Give start to generate new plan."})


@app.route("/updateprofile", methods=["GET", "POST"])
def update_profile():
    if "user_id" not in session:
        return redirect("/login")

    user_id = session["user_id"]
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()

    if request.method == "POST":
        name = request.form["name"]
        mobile = request.form["mobile"]
        email = request.form["email"]
        password = request.form["password"]
        password = generate_password_hash(password)

        cur.execute(
            "UPDATE users SET name=?, mobile=?, email=?, password=? WHERE id=?",
            (name, mobile, email, password, user_id)
        )
        conn.commit()
        conn.close()

        flash("✅ Profile updated successfully!", "success")
        return redirect("/updateprofile")

    # --- Fetch current user details ---
    cur.execute("SELECT name, mobile, email, password FROM users WHERE id=?", (user_id,))
    user = cur.fetchone()
    conn.close()

    return render_template("updateprofile.html", user=user)

@app.route('/edittopic', methods=['GET', 'POST'])
def edit_topic():
    topic_id = request.args.get('i')  # Get the topic id from URL
    
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    if request.method == 'POST':
        new_youtube = request.form['youtube']
        cursor.execute("UPDATE topics SET youtube=? WHERE id=?", (new_youtube, topic_id))
        conn.commit()
        conn.close()
        return redirect('/dashboard')  # Redirect after saving
    
    # GET request: fetch existing youtube link
    cursor.execute("SELECT youtube FROM topics WHERE id=?", (topic_id,))
    topic = cursor.fetchone()
    conn.close()
    
    return render_template('edittopic.html', topic=topic, topic_id=topic_id)

@app.route('/changestatus', methods=['GET'])
def change_status():
    usertopic_id = request.args.get('i')  # id from usertopics table

    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    today = datetime.today().strftime("%Y-%m-%d")
    # Update status to 'completed'
    cursor.execute("UPDATE usertopics SET status='completed' WHERE id=?", (usertopic_id,))
    conn.commit()
    cursor.execute("""
        SELECT COUNT(*)
        FROM usertopics u
        JOIN topics t ON u.topicid = t.id
        JOIN subject s ON s.id = t.suid
        WHERE u.user_id = ? AND u.studydate <= ? and status='pending'
    """, (session["user_id"], today))

    count = cursor.fetchone()[0]
    session["count"]=count
    conn.close()

    return redirect('/dashboard')
if __name__ == "__main__":
    app.run(debug=True)
