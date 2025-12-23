from werkzeug import generate_password_hash
hashed_password = generate_password_hash('admin123')
print(hashed_password)

