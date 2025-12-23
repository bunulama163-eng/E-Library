import os
import json
import uuid
import requests
from datetime import datetime
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename

app = Flask(__name__)
CORS(app)  # Enable CORS for frontend

# Configuration
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BOOKS_DIR = os.path.join(BASE_DIR, 'BOOKS')
DB_FILE = os.path.join(BASE_DIR, 'library.json')
ALLOWED_EXTENSIONS = {'pdf'}
MAX_FILE_SIZE = 100 * 1024 * 1024  # 100MB

# Create directories if they don't exist
os.makedirs(BOOKS_DIR, exist_ok=True)

# Initialize database if it doesn't exist
if not os.path.exists(DB_FILE):
    with open(DB_FILE, 'w') as f:
        json.dump({"books": []}, f, indent=2)

def load_db():
    with open(DB_FILE, 'r') as f:
        return json.load(f)

def save_db(data):
    with open(DB_FILE, 'w') as f:
        json.dump(data, f, indent=2)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def extract_drive_id(drive_link):
    """Extract file ID from various Google Drive link formats"""
    # Remove any extra whitespace
    drive_link = drive_link.strip()
    
    # Format 1: https://drive.google.com/file/d/FILE_ID/view
    if '/file/d/' in drive_link:
        parts = drive_link.split('/file/d/')
        if len(parts) > 1:
            file_id = parts[1].split('/')[0]
            return file_id
    
    # Format 2: https://drive.google.com/open?id=FILE_ID
    elif 'open?id=' in drive_link:
        return drive_link.split('open?id=')[1].split('&')[0]
    
    # Format 3: https://drive.google.com/uc?export=download&id=FILE_ID
    elif 'uc?export=download&id=' in drive_link:
        return drive_link.split('uc?export=download&id=')[1].split('&')[0]
    
    # Format 4: https://drive.google.com/uc?id=FILE_ID
    elif 'uc?id=' in drive_link:
        return drive_link.split('uc?id=')[1].split('&')[0]
    
    # Format 5: Direct ID or shortened URL
    elif 'drive.google.com' not in drive_link and len(drive_link) in [33, 44]:
        # Might be a direct file ID
        return drive_link
    
    return None

def download_from_drive(file_id, dest_path):
    """Download file from Google Drive using direct download method"""
    try:
        # Method 1: Direct download URL
        direct_url = f"https://drive.google.com/uc?export=download&id={file_id}"
        
        # Start a session to handle cookies
        session = requests.Session()
        
        # First request to get the confirmation token
        response = session.get(direct_url, stream=True)
        
        # Check if we need to confirm download for large files
        for key, value in response.cookies.items():
            if key.startswith('download_warning'):
                # Add confirmation token to URL
                params = {'confirm': value, 'id': file_id}
                response = session.get('https://drive.google.com/uc', params=params, stream=True)
                break
        
        # Save the file
        with open(dest_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=32768):
                if chunk:
                    f.write(chunk)
        
        # Check if file was downloaded successfully
        if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
            return True
        else:
            # Try alternative method if first method fails
            return download_from_drive_alternative(file_id, dest_path)
            
    except Exception as e:
        print(f"Error downloading from Drive: {str(e)}")
        # Try alternative method
        return download_from_drive_alternative(file_id, dest_path)

def download_from_drive_alternative(file_id, dest_path):
    """Alternative method to download from Google Drive"""
    try:
        # Alternative URL format
        url = f"https://docs.google.com/uc?export=download&id={file_id}"
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        response = requests.get(url, headers=headers, stream=True, timeout=30)
        
        # Handle large file confirmation
        content_disposition = response.headers.get('content-disposition', '')
        if 'attachment' not in content_disposition:
            # Try to get confirmation token
            for line in response.iter_lines():
                if b'confirm=' in line:
                    confirm = line.decode().split('confirm=')[1].split('&')[0]
                    url = f"https://docs.google.com/uc?export=download&id={file_id}&confirm={confirm}"
                    response = requests.get(url, headers=headers, stream=True, timeout=30)
                    break
        
        # Save file
        with open(dest_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
        
        return os.path.exists(dest_path) and os.path.getsize(dest_path) > 0
        
    except Exception as e:
        print(f"Alternative download failed: {str(e)}")
        return False

@app.route('/api/books', methods=['GET'])
def get_books():
    """Get all books from library"""
    try:
        db = load_db()
        return jsonify({
            'success': True,
            'books': db['books']
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/upload-file', methods=['POST'])
def upload_file():
    """Handle PDF file upload"""
    try:
        # Check if file is present
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No file provided'}), 400
        
        file = request.files['file']
        
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'success': False, 'error': 'Only PDF files are allowed'}), 400
        
        # Check file size
        file.seek(0, 2)  # Seek to end
        file_size = file.tell()
        file.seek(0)  # Reset pointer
        
        if file_size > MAX_FILE_SIZE:
            return jsonify({'success': False, 'error': 'File size exceeds 100MB limit'}), 400
        
        # Get form data
        title = request.form.get('title', '').strip()
        author = request.form.get('author', '').strip()
        category = request.form.get('category', '').strip()
        description = request.form.get('description', '').strip()
        
        if not title:
            return jsonify({'success': False, 'error': 'Book title is required'}), 400
        
        # Generate unique filename
        file_id = str(uuid.uuid4())
        original_filename = secure_filename(file.filename)
        file_extension = original_filename.rsplit('.', 1)[1].lower()
        new_filename = f"{file_id}.{file_extension}"
        file_path = os.path.join(BOOKS_DIR, new_filename)
        
        # Save file
        file.save(file_path)
        
        # Add book to database
        db = load_db()
        book = {
            'id': file_id,
            'title': title,
            'author': author or 'Unknown Author',
            'category': category or 'Other',
            'description': description,
            'type': 'pdf',
            'filename': new_filename,
            'original_filename': original_filename,
            'file_size': file_size,
            'file_path': file_path,
            'upload_date': datetime.now().isoformat(),
            'view_url': f'/api/view/{file_id}',
            'download_url': f'/api/download/{file_id}'
        }
        
        db['books'].append(book)
        save_db(db)
        
        return jsonify({
            'success': True,
            'message': 'File uploaded successfully',
            'book': book
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/upload-drive', methods=['POST'])
def upload_drive():
    """Handle Google Drive link upload"""
    try:
        data = request.json
        drive_link = data.get('drive_link', '').strip()
        title = data.get('title', '').strip()
        author = data.get('author', '').strip()
        category = data.get('category', '').strip()
        description = data.get('description', '').strip()
        
        if not drive_link:
            return jsonify({'success': False, 'error': 'Drive link is required'}), 400
        
        if not title:
            return jsonify({'success': False, 'error': 'Book title is required'}), 400
        
        # Extract file ID from drive link
        file_id = extract_drive_id(drive_link)
        if not file_id:
            return jsonify({
                'success': False, 
                'error': 'Invalid Google Drive link format. Please use a direct link to the file.'
            }), 400
        
        # Generate unique filename
        download_id = str(uuid.uuid4())
        file_path = os.path.join(BOOKS_DIR, f"{download_id}.pdf")
        
        # Download file from Google Drive
        print(f"Downloading file from Google Drive. ID: {file_id}")
        success = download_from_drive(file_id, file_path)
        
        if not success:
            return jsonify({
                'success': False,
                'error': 'Failed to download file from Google Drive. The file might not be publicly accessible or the link is invalid.'
            }), 400
        
        # Get file size
        file_size = os.path.getsize(file_path) if os.path.exists(file_path) else 0
        
        # Add book to database
        db = load_db()
        book = {
            'id': download_id,
            'title': title,
            'author': author or 'Unknown Author',
            'category': category or 'Other',
            'description': description,
            'type': 'drive',
            'drive_link': drive_link,
            'drive_id': file_id,
            'filename': f"{download_id}.pdf",
            'file_size': file_size,
            'file_path': file_path,
            'upload_date': datetime.now().isoformat(),
            'view_url': f'/api/view/{download_id}',
            'download_url': f'/api/download/{download_id}'
        }
        
        db['books'].append(book)
        save_db(db)
        
        return jsonify({
            'success': True,
            'message': 'Drive file downloaded successfully',
            'book': book
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'Error: {str(e)}'
        }), 500

@app.route('/api/view/<book_id>', methods=['GET'])
def view_book(book_id):
    """Serve PDF file for viewing"""
    try:
        db = load_db()
        book = next((b for b in db['books'] if b['id'] == book_id), None)
        
        if not book:
            return jsonify({'success': False, 'error': 'Book not found'}), 404
        
        if not os.path.exists(book['file_path']):
            return jsonify({'success': False, 'error': 'File not found'}), 404
        
        return send_file(book['file_path'], mimetype='application/pdf')
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/download/<book_id>', methods=['GET'])
def download_book(book_id):
    """Download PDF file"""
    try:
        db = load_db()
        book = next((b for b in db['books'] if b['id'] == book_id), None)
        
        if not book:
            return jsonify({'success': False, 'error': 'Book not found'}), 404
        
        if not os.path.exists(book['file_path']):
            return jsonify({'success': False, 'error': 'File not found'}), 404
        
        download_name = book.get('original_filename', f"{book['title']}.pdf")
        download_name = secure_filename(download_name)
        
        return send_file(
            book['file_path'],
            as_attachment=True,
            download_name=download_name
        )
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/delete/<book_id>', methods=['DELETE'])
def delete_book(book_id):
    """Delete book from library"""
    try:
        db = load_db()
        book = next((b for b in db['books'] if b['id'] == book_id), None)
        
        if not book:
            return jsonify({'success': False, 'error': 'Book not found'}), 404
        
        # Remove file from BOOKS folder
        if os.path.exists(book['file_path']):
            try:
                os.remove(book['file_path'])
            except:
                pass  # Ignore if file doesn't exist
        
        # Remove from database
        db['books'] = [b for b in db['books'] if b['id'] != book_id]
        save_db(db)
        
        return jsonify({
            'success': True,
            'message': 'Book deleted successfully'
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/stats', methods=['GET'])
def get_stats():
    """Get library statistics"""
    try:
        db = load_db()
        total_books = len(db['books'])
        pdf_count = len([b for b in db['books'] if b['type'] == 'pdf'])
        drive_count = len([b for b in db['books'] if b['type'] == 'drive'])
        
        return jsonify({
            'success': True,
            'stats': {
                'total_books': total_books,
                'pdf_count': pdf_count,
                'drive_count': drive_count
            }
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        'success': True,
        'status': 'running',
        'books_dir': BOOKS_DIR,
        'db_file': DB_FILE
    })

if __name__ == '__main__':
    print("=" * 60)
    print("E-Library System Starting...")
    print("=" * 60)
    print(f"📚 Books will be stored in: {BOOKS_DIR}")
    print(f"🗄️  Database file: {DB_FILE}")
    print(f"🌐 Server running on: http://localhost:5000")
    print(f"📄 Frontend should be opened separately")
    print("=" * 60)
    print("\n📦 Make sure to install required packages:")
    print("   pip install flask flask-cors requests")
    print("=" * 60)
    
    # Check if BOOKS directory exists
    if not os.path.exists(BOOKS_DIR):
        os.makedirs(BOOKS_DIR)
        print(f"✅ Created BOOKS directory at: {BOOKS_DIR}")
    
    # Check if DB file exists
    if not os.path.exists(DB_FILE):
        with open(DB_FILE, 'w') as f:
            json.dump({"books": []}, f, indent=2)
        print(f"✅ Created database file at: {DB_FILE}")
    
    print("\n🚀 Starting server...")
    app.run(debug=True, port=5000)