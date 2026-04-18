import sqlite3

conn = sqlite3.connect('database.db')
cursor = conn.cursor()

# Count students
cursor.execute('SELECT COUNT(*) FROM users WHERE role = ?', ('student',))
student_count = cursor.fetchone()[0]

# Count all users
cursor.execute('SELECT COUNT(*) FROM users')
total_users = cursor.fetchone()[0]

# Count attendance records
cursor.execute('SELECT COUNT(*) FROM attendance')
attendance_count = cursor.fetchone()[0]

# Count activity logs
cursor.execute('SELECT COUNT(*) FROM activity_logs')
activity_count = cursor.fetchone()[0]

# Sample student list
cursor.execute('SELECT id, username, role FROM users WHERE role = ? LIMIT 5', ('student',))
samples = cursor.fetchall()

print("=" * 50)
print("DATABASE VERIFICATION")
print("=" * 50)
print(f"Total Students: {student_count}")
print(f"Total Users: {total_users}")
print(f"Total Attendance Records: {attendance_count}")
print(f"Total Activity Logs: {activity_count}")
print("\nSample Students:")
for student_id, username, role in samples:
    print(f"  - {student_id}: {username} ({role})")
print("=" * 50)

conn.close()
