import os
import sqlite3
import random
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "database.db")


def create_connection():
    return sqlite3.connect(DB_PATH)


def create_tables(conn):
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('student', 'teacher', 'admin', 'cr')),
            roll_no TEXT UNIQUE,
            name TEXT,
            mobile TEXT,
            email TEXT,
            section TEXT,
            domain TEXT CHECK (domain IN ('CSE', 'ECE', 'MECH', 'EEE', NULL)),
            is_approved INTEGER DEFAULT 1
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            period TEXT NOT NULL DEFAULT 'Morning',
            status TEXT NOT NULL CHECK (status IN ('Present', 'Absent', 'Leave')),
            FOREIGN KEY (student_id) REFERENCES users(id)
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_id INTEGER NOT NULL,
            login_time TEXT NOT NULL,
            last_activity TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('Active', 'Inactive')),
            FOREIGN KEY (student_id) REFERENCES users(id)
        )
        """
    )
    conn.commit()


def seed_data(conn):
    cursor = conn.cursor()
    cursor.execute("DELETE FROM activity_logs")
    cursor.execute("DELETE FROM attendance")
    cursor.execute("DELETE FROM users")

    admin_password = generate_password_hash("swarup@22")
    teacher_password = generate_password_hash("teacher123")

    # Add default admin and teacher accounts only. Students will register through the website.
    cursor.execute(
        "INSERT INTO users (username, password, role, name, is_approved) VALUES (?, ?, ?, ?, ?)",
        ("swarup", admin_password, "admin", "Site Administrator", 1),
    )
    cursor.execute(
        "INSERT INTO users (username, password, role, name, is_approved) VALUES (?, ?, ?, ?, ?)",
        ("teacher1", teacher_password, "teacher", "Teacher One", 1),
    )
    cursor.execute(
        "INSERT INTO users (username, password, role, name, is_approved) VALUES (?, ?, ?, ?, ?)",
        ("teacher2", teacher_password, "teacher", "Teacher Two", 1),
    )

    conn.commit()


def initialize_database():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = create_connection()
    create_tables(conn)
    seed_data(conn)
    conn.close()
    print(f"Database created at {DB_PATH}")


if __name__ == "__main__":
    initialize_database()
