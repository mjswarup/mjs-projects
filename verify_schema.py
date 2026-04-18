import sqlite3

conn = sqlite3.connect('database.db')
conn.row_factory = sqlite3.Row
cursor = conn.cursor()

# Check student schema
cursor.execute('SELECT * FROM users WHERE role = ? LIMIT 1', ('student',))
student = cursor.fetchone()

print("=" * 60)
print("STUDENT RECORD VERIFICATION")
print("=" * 60)

if student:
    print("\nStudent Fields:")
    for key in student.keys():
        print(f"  {key}: {student[key]}")
else:
    print("No students found!")

# Check admin user
cursor.execute('SELECT * FROM users WHERE role = ? LIMIT 1', ('admin',))
admin = cursor.fetchone()

print("\n" + "=" * 60)
print("ADMIN RECORD VERIFICATION")
print("=" * 60)

if admin:
    print("\nAdmin Fields:")
    for key in admin.keys():
        print(f"  {key}: {admin[key]}")
else:
    print("No admin found!")

conn.close()
