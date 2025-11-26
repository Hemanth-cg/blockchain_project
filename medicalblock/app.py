from flask import Flask, render_template, request, redirect, url_for, flash
from flask import Flask, render_template, request, redirect, session, g
import os
import cv2
import numpy as np
import sqlite3
import os
import hashlib
import json
import datetime
import os
from werkzeug.utils import secure_filename

from PIL import Image
import numpy as np
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from Crypto.Random import get_random_bytes
from PIL import Image
import io



app = Flask(__name__)
app.secret_key = 'supersecretkey'
app.config['UPLOAD_FOLDER'] = 'uploads'

def create_connection():
    conn = sqlite3.connect('faces.db')
    return conn

app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MODEL_FOLDER'] = 'models'
admin_username = 'admin'
admin_password = 'password'
# Define allowed file extensions
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg'}

DATABASE = 'file_share.db'

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()
# Function to encrypt an image
def encrypt_image(image_path, key):
    # Open the image file
    with open(image_path, 'rb') as f:
        image_bytes = f.read()

    # Encrypt the image bytes
    cipher = AES.new(key, AES.MODE_CBC)
    encrypted_data = cipher.iv + cipher.encrypt(pad(image_bytes, AES.block_size))
    

    return encrypted_data

# Function to decrypt an image
def decrypt_image(encrypted_data, key):
    # Extract the initialization vector from the encrypted data
    iv = encrypted_data[:AES.block_size]
    encrypted_data = encrypted_data[AES.block_size:]

    # Decrypt the image bytes
    cipher = AES.new(key, AES.MODE_CBC, iv)
    decrypted_data = unpad(cipher.decrypt(encrypted_data), AES.block_size)

    return decrypted_data

# Initialize SQLite database
def init_db():
    with app.app_context():
        db = get_db()
        c = db.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY,
                        username TEXT UNIQUE,
                        password TEXT,
                        phno TEXT,
                        email TEXT,
                        address TEXT,
                        utype TEXT
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS files (
                        id INTEGER PRIMARY KEY,
                        user_id INTEGER,
                        filename TEXT,
                        file_path TEXT,
                        timestamp TEXT,
                        hash TEXT,
                        key TEXT,
                        FOREIGN KEY(user_id) REFERENCES users(id)
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS blockchain (
                        block_index INTEGER PRIMARY KEY,
                        timestamp TEXT,
                        previous_hash TEXT,
                        transactions TEXT,
                        nonce INTEGER
                    )''')
        c.execute('''CREATE TABLE IF NOT EXISTS shared_files (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        file_id INTEGER,
                        recipient_id INTEGER,
                        uid INTEGER,
                        FOREIGN KEY (file_id) REFERENCES files(id),
                        FOREIGN KEY (recipient_id) REFERENCES users(id)
                    )''')
        db.commit()

# Initialize database when the application starts
init_db()

def hash_block(block):
    return hashlib.sha256(json.dumps(block, sort_keys=True).encode()).hexdigest()

def create_genesis_block():
    return {
        'index': 0,
        'timestamp': str(datetime.datetime.now()),
        'previous_hash': '0',
        'transactions': [],
        'nonce': 0
    }

def proof_of_work(block):
    while True:
        block_hash = hash_block(block)
        if block_hash[:4] == '0000':
            return block_hash
        else:
            block['nonce'] += 1

def create_block(prev_block_hash, transactions):
    block = {
        'index': len(get_blockchain()),
        'timestamp': str(datetime.datetime.now()),
        'previous_hash': prev_block_hash,
        'transactions': transactions,
        'nonce': 0
    }
    proof_of_work(block)
    return block

def add_block(block):
    db = get_db()
    c = db.cursor()
    c.execute('''INSERT INTO blockchain (timestamp, previous_hash, transactions, nonce)
                 VALUES (?, ?, ?, ?)''', (block['timestamp'], block['previous_hash'], json.dumps(block['transactions']), block['nonce']))
    db.commit()

def get_blockchain():
    db = get_db()
    c = db.cursor()
    c.execute('''SELECT * FROM blockchain ORDER BY block_index ASC''')
    return c.fetchall()

# Function to check if a filename has an allowed extension
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def load_user_data():
    conn = sqlite3.connect('faces.db')
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, age, gender, image_path FROM users")
    users = cursor.fetchall()
    conn.close()
    return users

def load_model():
    recognizer = cv2.face.LBPHFaceRecognizer_create()
    recognizer.read(os.path.join(app.config['MODEL_FOLDER'], 'model.yml'))
    return recognizer


# Train the face recognition model
def train_model():
    face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    recognizer = cv2.face.LBPHFaceRecognizer_create()

    users = load_user_data()
    faces = []
    labels = []

    for user in users:
        user_id, _, _, _, image_path = user
        if os.path.exists(image_path):
            image = cv2.imread(image_path)
            gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            faces.append(gray_image)
            labels.append(user_id)

    if len(set(labels)) < 2:
        print("At least two different users are required for training.")
        return

    recognizer.train(faces, np.array(labels))
    recognizer.save(os.path.join(app.config['MODEL_FOLDER'], 'model.yml'))
    print("Model trained successfully.")
    
@app.route('/upload', methods=['POST'])
def upload_file():
    if 'username' not in session:
        return redirect('/login')

    file = request.files['file']
    filename = file.filename
    file_path = os.path.join('uploads', filename)
    file.save(file_path)

    # Calculate hash of the file
    with open(file_path, 'rb') as f:
        file_data = f.read()
        file_hash = hashlib.sha256(file_data).hexdigest()

    # Retrieve user id from session
    db = get_db()
    c = db.cursor()
    c.execute('''SELECT id FROM users WHERE username = ?''', (session['username'],))
    user_id = c.fetchone()[0]

    key = get_random_bytes(16)
    encrypted_data = encrypt_image(file_path, key)
    c.execute('''INSERT INTO files (user_id, filename, file_path, timestamp, hash,key)
                     VALUES (?, ?, ?, ?, ?,?)''', (user_id, encrypted_data, file_path, str(datetime.datetime.now()), file_hash,key))
    db.commit()

    # Create a transaction for blockchain
    transaction = {
        'user_id': user_id,
        'filename': filename,
        'timestamp': str(datetime.datetime.now()),
        'file_hash': file_hash
    }

    # Retrieve previous hash of the latest block
    prev_block_hash = get_blockchain()[-1][2] if get_blockchain() else '0'

    # Create a new block
    block = create_block(prev_block_hash, [transaction])
    add_block(block)

    return redirect('/upload1')



@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        db = get_db()
        c = db.cursor()
        c.execute('''SELECT * FROM users WHERE username = ? AND password = ?''', (username, password))
        user = c.fetchone()
        if user:
            session['username'] = username
            return redirect('/up')
        else:
            return render_template('login.html', message='Invalid username or password')
    return render_template('login.html', message='')


# Function to fetch shared files
def get_shared_files():
    db = get_db()
    c = db.cursor()
    user_id = get_user_id(session['username'])
    c.execute('''SELECT files.id,files.filename,users.username, files.timestamp, files.hash
                 FROM files 
                 INNER JOIN users ON files.user_id = users.id''')
    result = c.fetchall()
    #print(result)  # Debugging
    return result

# Route to display shared files
@app.route('/shared_files')
def shared_files():
    if 'username' not in session:
        return redirect('/login')
    
    files = get_shared_files()
    #print(files)  # Debugging
    return render_template('shared_files.html', files=files)


# Function to fetch blockchain details
def get_blockchain_details():
    db = get_db()
    c = db.cursor()
    c.execute('''SELECT * FROM blockchain''')
    return c.fetchall()

# Route to display blockchain details
@app.route('/blockchain_details')
def blockchain_details():
    if 'username' not in session:
        return redirect('/login')
    
    blockchain = get_blockchain_details()
    return render_template('blockchain_details.html', blockchain=blockchain)

def get_users():
    db = get_db()
    c = db.cursor()
    c.execute('SELECT id, username FROM users')
    users = c.fetchall()
    #print(users)  # Debugging
    return users


# Function to fetch user id by username
def get_user_id(username):
    db = get_db()
    c = db.cursor()
    c.execute('SELECT id FROM users WHERE username = ?', (username,))
    user = c.fetchone()
    if user:
        return user[0]
    return None

@app.route('/up')
def index1():
    return redirect('/upload1')

@app.route('/upload1', methods=['GET', 'POST'])
def upload_file1():
    if 'username' not in session:
        return redirect('/login')

    users = get_users()

    if request.method == 'POST':
        file = request.files['file']
        filename = file.filename
        rec_id = request.form['recipient']
        file_path = os.path.join('uploads', filename)
        file.save(file_path)
        
        

        # Calculate hash of the file
        with open(file_path, 'rb') as f:
            file_data = f.read()
            file_hash = hashlib.sha256(file_data).hexdigest()

        # Retrieve user id from session
        user_id = get_user_id(session['username'])

        # Save file info to database
        db = get_db()
        c = db.cursor()
        
        encrypted_data = encrypt_image(file_path, key)
        #print(encrypted_data)
        c.execute('''INSERT INTO files (user_id, filename, file_path, timestamp, hash)
                     VALUES (?, ?, ?, ?, ?)''', (rec_id, encrypted_data, file_path, str(datetime.datetime.now()), file_hash))
        db.commit()

        # Share file with selected recipients
        recipients = request.form.getlist('recipients')
        for recipient_id in recipients:
            c.execute('''INSERT INTO shared_files (file_id, recipient_id,user_id) VALUES (?, ?,?)''', (c.lastrowid, recipient_id,user_id))
            db.commit()

        #return redirect('/')

    return render_template('upload.html', users=users)

@app.route('/download/<file_id>')
def download_file(file_id):
    if 'username' not in session:
        return redirect('/login')

    # Fetch file path from the database using file_id
    db = get_db()
    c = db.cursor()
    c.execute('''SELECT file_path FROM files WHERE id = ?''', (file_id,))
    file_path = c.fetchone()[0]

    # Serve the file for download
    return send_file(file_path, as_attachment=True)

@app.route('/download1/<file_id>')
def download_file1(file_id):
    if 'username' not in session:
        return redirect('/login')

    # Fetch file path from the database using file_id
    db = get_db()
    c = db.cursor()
    c.execute('''SELECT filename,key FROM files WHERE id = ?''', (file_id,))
    file_path = c.fetchall()[0]
    key=file_path[1]

    file_path=file_path[0]

    
    
    #print(file_path)
    #print(key)

    decrypted_data = decrypt_image(file_path, key)

    # Display the decrypted image
    image = Image.open(io.BytesIO(decrypted_data))
    image.show()

    files = get_shared_files()
    #print(files)  # Debugging
    return render_template('shared_files.html', files=files)

@app.route('/shared_files1')
def shared_files1():
    # Check if user is logged in
    if 'username' not in session:
        return redirect('/login')

    # Get user ID of the current user
    user_id = get_user_id(session['username'])
    if user_id is None:
        # Redirect to login if user ID not found
        return redirect('/login')

    try:
        # Fetch shared files for the current user
        db = get_db()
        c = db.cursor()
        c.execute('''SELECT files.id, files.filename 
                     FROM files 
                     INNER JOIN shared_files ON files.id = shared_files.file_id 
                     WHERE shared_files.recipient_id = users.id''')
        shared_files = c.fetchall()
        db.close()

        # Log shared files
        app.logger.info(f"Shared files for user {session['username']}: {shared_files}")

        return render_template('shared_files.html', shared_files=shared_files)
    except Exception as e:
        # Log and handle exceptions
        app.logger.error(f"Error fetching shared files: {e}")
        return "An error occurred while fetching shared files. Please try again later."


@app.route('/logout')
def logout():
    session.pop('username', None)
    return redirect('/login')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        phno = request.form['phno']
        email = request.form['email']
        adrs = request.form['adrs']
        utype = request.form['utype']
        db = get_db()
        c = db.cursor()
        c.execute('''INSERT INTO users (username, password,phno,email,address,utype) VALUES (?, ?,?,?,?,?)''', (username, password,phno,email,adrs,utype))
        db.commit()
        return redirect('/login')
    return render_template('register.html')

@app.route('/admin', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        if username == admin_username and password == admin_password:
            session['username'] = username
            return redirect(url_for('admin_panel'))
        else:
            flash('Invalid username or password')
    return render_template('admin_login.html')

@app.route('/admin_panel')
def admin_panel():
    return render_template('admin_panel.html')

@app.route('/register_face', methods=['GET', 'POST'])
def register_face():
    if request.method == 'POST':
        name = request.form['name']
        age = request.form['age']
        gender = request.form['gender']
        file = request.files['file']

        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)

            conn = create_connection()
            cursor = conn.cursor()
            cursor.execute('''INSERT INTO users (name, age, gender, image_path)
                              VALUES (?, ?, ?, ?)''', (name, age, gender, filepath))
            conn.commit()
            conn.close()

            flash('Face registered successfully')
            return redirect(url_for('register_face'))

    return render_template('register_face.html')

@app.route('/train_model')
def train_model_route():
    train_model()
    flash('Model trained successfully')
    return redirect(url_for('admin_panel'))

@app.route('/file_sharing')
def file_sharing():
    return render_template('upload.html')

@app.route('/recognize_face')
def recognize_face():
    recognizer = load_model()
    face_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
    users = load_user_data()

    camera = cv2.VideoCapture(0)

    while True:
        ret, frame = camera.read()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(gray, scaleFactor=1.3, minNeighbors=5)

        for (x, y, w, h) in faces:
            roi_gray = gray[y:y+h, x:x+w]
            label, confidence = recognizer.predict(roi_gray)

            if confidence < 100:  # Adjust threshold as needed
                name = [user[1] for user in users if user[0] == label][0]
                
                cv2.putText(frame, f'Name: {name}', (x, y-10), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
                return redirect(url_for('login'))
                
            else:
                cv2.putText(frame, 'Unknown', (x, y-10), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)

            cv2.rectangle(frame, (x, y), (x+w, y+h), (255, 0, 0), 2)

        cv2.imshow('Face Recognition', frame)
        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    camera.release()
    cv2.destroyAllWindows()

    return redirect(url_for('admin_panel'))

@app.route('/test')
def test():
    return render_template('home.html')


if __name__ == '__main__':
    if not os.path.exists('uploads'):
        os.makedirs('uploads')
    app.run(debug=True)


