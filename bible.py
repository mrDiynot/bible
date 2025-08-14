from flask import Flask, request, jsonify, render_template_string
from flask_cors import CORS
import google.generativeai as genai
import requests
import os
import json
import PyPDF2
from werkzeug.utils import secure_filename
import tempfile
from datetime import datetime
import re

app = Flask(__name__)
CORS(app)

# Configuration
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY', 'AIzaSyD9naBB_aW689F2At5o88AgWUloV6n5x-M')
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel('gemini-1.5-flash')

# Bible API configuration
BIBLE_API_BASE = "https://api.scripture.api.bible/v1/bibles"
BIBLE_API_KEY = os.getenv('BIBLE_API_KEY', 'your_bible_api_key_here')  # Get from https://scripture.api.bible/
BIBLE_ID = "de4e12af7f28f599-02"  # King James Version

# Upload configuration
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'pdf'}
MAX_FILE_SIZE = 16 * 1024 * 1024  # 16MB

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_FILE_SIZE

# Create upload directory if it doesn't exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Store conversation history and uploaded PDFs content
conversations = {}
pdf_contents = {}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def extract_text_from_pdf(pdf_path):
    """Extract text from PDF file"""
    try:
        text = ""
        with open(pdf_path, 'rb') as file:
            pdf_reader = PyPDF2.PdfReader(file)
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
        return text
    except Exception as e:
        print(f"Error extracting PDF text: {e}")
        return None

def search_bible_verses(query, limit=5):
    """Search for Bible verses using Bible API"""
    try:
        headers = {
            'api-key': BIBLE_API_KEY
        }
        
        # Search for verses
        search_url = f"{BIBLE_API_BASE}/{BIBLE_ID}/search"
        params = {
            'query': query,
            'limit': limit
        }
        
        response = requests.get(search_url, headers=headers, params=params)
        
        if response.status_code == 200:
            data = response.json()
            verses = []
            
            for passage in data.get('data', {}).get('passages', []):
                verse_info = {
                    'reference': passage.get('reference', ''),
                    'content': passage.get('content', '').replace('<p>', '').replace('</p>', ''),
                    'book': passage.get('bibleId', '')
                }
                verses.append(verse_info)
            
            return verses
        else:
            # Fallback: return some common verses related to the query
            return get_fallback_verses(query)
            
    except Exception as e:
        print(f"Bible API error: {e}")
        return get_fallback_verses(query)

def get_fallback_verses(query):
    """Fallback verses when API is not available"""
    fallback_verses = {
        'love': [
            {'reference': 'John 3:16', 'content': 'For God so loved the world, that he gave his only begotten Son, that whosoever believeth in him should not perish, but have everlasting life.'},
            {'reference': '1 Corinthians 13:4-5', 'content': 'Charity suffereth long, and is kind; charity envieth not; charity vaunteth not itself, is not puffed up, Doth not behave itself unseemly, seeketh not her own, is not easily provoked, thinketh no evil;'}
        ],
        'faith': [
            {'reference': 'Hebrews 11:1', 'content': 'Now faith is the substance of things hoped for, the evidence of things not seen.'},
            {'reference': 'Romans 10:17', 'content': 'So then faith cometh by hearing, and hearing by the word of God.'}
        ],
        'peace': [
            {'reference': 'Philippians 4:7', 'content': 'And the peace of God, which passeth all understanding, shall keep your hearts and minds through Christ Jesus.'},
            {'reference': 'John 14:27', 'content': 'Peace I leave with you, my peace I give unto you: not as the world giveth, give I unto you. Let not your heart be troubled, neither let it be afraid.'}
        ],
        'hope': [
            {'reference': 'Romans 15:13', 'content': 'Now the God of hope fill you with all joy and peace in believing, that ye may abound in hope, through the power of the Holy Ghost.'},
            {'reference': 'Jeremiah 29:11', 'content': 'For I know the thoughts that I think toward you, saith the Lord, thoughts of peace, and not of evil, to give you an expected end.'}
        ]
    }
    
    query_lower = query.lower()
    for key, verses in fallback_verses.items():
        if key in query_lower:
            return verses[:2]
    
    # Default verses
    return [
        {'reference': 'Psalm 119:105', 'content': 'Thy word is a lamp unto my feet, and a light unto my path.'},
        {'reference': 'Joshua 1:9', 'content': 'Have not I commanded thee? Be strong and of a good courage; be not afraid, neither be thou dismayed: for the Lord thy God is with thee whithersoever thou goest.'}
    ]

def generate_bible_study_lesson(topic):
    """Generate a Bible study lesson plan"""
    prompt = f"""
    Create a comprehensive Bible study lesson plan on the topic: "{topic}"

    Please structure the response using Markdown format for better readability:
    # Lesson Title
    ## Objective
    (what participants will learn)
    
    ## Key Scripture Passages
    - Reference: Content (brief)
    
    ## Discussion Questions
    1. Question 1
    2. Question 2
    
    ## Practical Application
    (how to apply this in daily life)
    
    ## Closing Prayer Suggestion
    (suggested prayer)

    Keep it suitable for a group study setting and make it engaging and practical.
    """
    
    try:
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        return f"I apologize, but I'm having trouble generating the lesson plan right now. Error: {str(e)}"

def get_bible_response(user_message, session_id, pdf_context=None):
    """Generate response using Gemini AI with Bible knowledge"""
    
    # Get conversation history
    if session_id not in conversations:
        conversations[session_id] = []
    
    conversation_history = conversations[session_id]
    
    # Build context
    context = """
    You are a knowledgeable and friendly Bible study assistant. You help people understand the Bible, 
    provide relevant verses, generate study materials, and answer biblical questions. 
    Always be respectful, encouraging, and biblically sound in your responses.
    
    Guidelines:
    - Provide clear, helpful answers about Bible topics
    - Include relevant Bible verses when appropriate
    - Be encouraging and supportive
    - If asked about controversial topics, present balanced biblical perspectives
    - For study lessons, make them practical and engaging
    - Structure your responses using Markdown for better readability: use # for headers, - for lists, **bold** for emphasis, etc.
    """
    
    # Add PDF context if available
    if pdf_context:
        context += f"\n\nAdditional Context from uploaded document:\n{pdf_context[:2000]}..."
    
    # Add conversation history
    if conversation_history:
        context += "\n\nConversation History:\n"
        for msg in conversation_history[-5:]:  # Last 5 messages
            context += f"User: {msg['user']}\nAssistant: {msg['assistant']}\n"
    
    context += f"\n\nCurrent User Message: {user_message}"
    
    try:
        response = model.generate_content(context)
        ai_response = response.text
        
        # Store conversation
        conversations[session_id].append({
            'user': user_message,
            'assistant': ai_response,
            'timestamp': datetime.now().isoformat()
        })
        
        # Keep only last 10 exchanges
        if len(conversations[session_id]) > 10:
            conversations[session_id] = conversations[session_id][-10:]
        
        return ai_response
        
    except Exception as e:
        return f"I apologize, but I'm having trouble processing your request right now. Please try again. Error: {str(e)}"

@app.route('/')
def index():
    """Serve the chat interface"""
    # Read the HTML file content
    try:
        # Enhanced HTML with better UI, PDF preview/cancel, combined send with text+PDF
        return """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI Bible Study Assistant</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/marked/4.0.0/marked.min.css">
    <script src="https://cdnjs.cloudflare.com/ajax/libs/marked/4.0.0/marked.min.js"></script>
    <style>
        body {
            background: linear-gradient(135deg, #f5f7fa 0%, #c3cfe2 100%);
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            min-height: 100vh;
            display: flex;
            justify-content: center;
            align-items: center;
            padding: 20px;
        }
        .chat-container {
            max-width: 800px;
            width: 100%;
            background: white;
            border-radius: 20px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.1);
            overflow: hidden;
        }
        .chat-header {
            background: linear-gradient(to right, #667eea, #764ba2);
            color: white;
            padding: 20px;
            text-align: center;
        }
        .chat-header h1 {
            font-size: 1.5rem;
            margin: 0;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
        }
        .chat-header p {
            margin: 5px 0 0;
            opacity: 0.8;
        }
        .chat-box {
            height: 500px;
            overflow-y: auto;
            padding: 20px;
            background: #f8f9fa;
        }
        .message {
            margin: 15px 0;
            padding: 15px 20px;
            border-radius: 15px;
            max-width: 85%;
            position: relative;
        }
        .user-message {
            background: #4e54c8;
            color: white;
            margin-left: auto;
            border-bottom-right-radius: 0;
        }
        .bot-message {
            background: #ffffff;
            color: #333;
            margin-right: auto;
            border: 1px solid #eee;
            border-bottom-left-radius: 0;
        }
        .bot-message-content {
            line-height: 1.6;
        }
        .verse {
            background: #fff8dc;
            border-left: 5px solid #ffd700;
            padding: 15px;
            margin: 10px 0;
            border-radius: 8px;
            font-style: italic;
        }
        .input-area {
            padding: 15px;
            border-top: 1px solid #eee;
            background: white;
        }
        .input-group {
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .input-group input[type="text"] {
            flex: 1;
            border-radius: 30px;
            padding: 12px 20px;
            border: 1px solid #ddd;
        }
        .input-group button {
            border-radius: 30px;
            padding: 12px 25px;
            background: linear-gradient(to right, #667eea, #764ba2);
            color: white;
            border: none;
            transition: transform 0.2s;
        }
        .input-group button:hover {
            transform: scale(1.05);
        }
        .file-upload {
            display: flex;
            align-items: center;
            gap: 10px;
            margin-top: 10px;
            padding: 10px;
            background: #f8f9fa;
            border-radius: 10px;
        }
        .file-upload input[type="file"] {
            display: none;
        }
        .file-upload label {
            cursor: pointer;
            color: #667eea;
            display: flex;
            align-items: center;
            gap: 5px;
        }
        .file-preview {
            display: flex;
            align-items: center;
            gap: 10px;
            padding: 8px 15px;
            background: #e9ecef;
            border-radius: 20px;
        }
        .file-preview span {
            color: #333;
        }
        .file-preview button {
            background: none;
            border: none;
            color: #dc3545;
            cursor: pointer;
        }
        .footer {
            text-align: center;
            padding: 10px;
            color: #666;
            font-size: 0.8rem;
            border-top: 1px solid #eee;
        }
        .online-status {
            display: inline-flex;
            align-items: center;
            gap: 5px;
            background: rgba(255,255,255,0.2);
            padding: 5px 15px;
            border-radius: 20px;
            font-size: 0.9rem;
        }
        .online-dot {
            width: 10px;
            height: 10px;
            background: #28a745;
            border-radius: 50%;
            animation: pulse 2s infinite;
        }
        @keyframes pulse {
            0% { transform: scale(1); }
            50% { transform: scale(1.1); }
            100% { transform: scale(1); }
        }
        /* Scrollbar styling */
        .chat-box::-webkit-scrollbar {
            width: 6px;
        }
        .chat-box::-webkit-scrollbar-thumb {
            background: #ccc;
            border-radius: 10px;
        }
    </style>
</head>
<body>
    <div class="chat-container">
        <div class="chat-header">
            <h1><i class="fas fa-bible"></i> AI Bible Study Assistant</h1>
            <p>Your faithful companion for biblical insights and studies</p>
            <span class="online-status"><span class="online-dot"></span> Online</span>
        </div>
        <div class="chat-box" id="chatBox"></div>
        <div class="input-area">
            <div class="input-group">
                <input type="text" class="form-control" id="userInput" placeholder="Ask a question or request a Bible study...">
                <button class="btn" onclick="sendMessage()"><i class="fas fa-paper-plane"></i> Send</button>
            </div>
            <div class="file-upload" id="fileUploadArea">
                <label for="pdfUpload"><i class="fas fa-paperclip"></i> Attach PDF</label>
                <input type="file" id="pdfUpload" accept=".pdf" onchange="handleFileSelect()">
                <div class="file-preview" id="filePreview" style="display: none;">
                    <span id="fileName"></span>
                    <button onclick="cancelUpload()"><i class="fas fa-times"></i></button>
                </div>
            </div>
        </div>
        <div class="footer">
            💫 Built by Sami from Upwork
        </div>
    </div>

    <script src="https://cdn.jsdelivr.net/npm/axios/dist/axios.min.js"></script>
    <script>
        const sessionId = Math.random().toString(36).substring(2); // Unique session ID
        const chatBox = document.getElementById('chatBox');
        const userInput = document.getElementById('userInput');
        const pdfUpload = document.getElementById('pdfUpload');
        const filePreview = document.getElementById('filePreview');
        const fileNameSpan = document.getElementById('fileName');

        // Load conversation history from local storage
        let conversation = JSON.parse(localStorage.getItem(sessionId)) || [];

        // Display conversation history
        function displayConversation() {
            chatBox.innerHTML = '';
            conversation.forEach(msg => {
                addMessageToChat(msg.sender, msg.text, msg.verses);
            });
            chatBox.scrollTop = chatBox.scrollHeight;
        }

        // Add a message to the chat box
        function addMessageToChat(sender, text, verses = []) {
            const messageDiv = document.createElement('div');
            messageDiv.className = `message ${sender === 'user' ? 'user-message' : 'bot-message'}`;
            
            // For bot, parse Markdown
            let content = sender === 'user' ? text : marked.parse(text);
            messageDiv.innerHTML = `
                <div class="bot-message-content">
                    <strong>${sender === 'user' ? 'You' : 'Assistant'}:</strong>
                    ${content}
                </div>
            `;
            chatBox.appendChild(messageDiv);

            // Add verses if any
            verses.forEach(verse => {
                const verseDiv = document.createElement('div');
                verseDiv.className = 'verse';
                verseDiv.innerHTML = `<strong>${verse.reference}:</strong> ${verse.content}`;
                chatBox.appendChild(verseDiv);
            });

            chatBox.scrollTop = chatBox.scrollHeight;
        }

        // Handle file selection
        function handleFileSelect() {
            const file = pdfUpload.files[0];
            if (file) {
                fileNameSpan.textContent = file.name;
                filePreview.style.display = 'flex';
            }
        }

        // Cancel upload
        function cancelUpload() {
            pdfUpload.value = '';
            filePreview.style.display = 'none';
        }

        // Send user message and/or PDF
        async function sendMessage() {
            const message = userInput.value.trim();
            const file = pdfUpload.files[0];
            let hasContent = message || file;

            if (!hasContent) return;

            // Add user message to chat if text exists
            if (message) {
                conversation.push({ sender: 'user', text: message, verses: [] });
                addMessageToChat('user', message);
            }

            // If file, upload PDF first
            if (file) {
                const formData = new FormData();
                formData.append('pdf', file);
                formData.append('session_id', sessionId);

                try {
                    const uploadResponse = await axios.post('http://localhost:5000/upload_pdf', formData, {
                        headers: { 'Content-Type': 'multipart/form-data' }
                    });

                    if (uploadResponse.data.success) {
                        conversation.push({ sender: 'bot', text: 'PDF uploaded and processed successfully! Now using it in context.', verses: [] });
                        addMessageToChat('bot', 'PDF uploaded and processed successfully! Now using it in context.');
                    } else {
                        addMessageToChat('bot', `Error: ${uploadResponse.data.error}`);
                    }
                } catch (error) {
                    addMessageToChat('bot', 'Error uploading PDF. Please try again.');
                    console.error(error);
                    return; // Don't send message if upload fails
                }

                // Clear file after upload
                cancelUpload();
            }

            // Send text message if exists
            if (message) {
                userInput.value = '';

                try {
                    const response = await axios.post('http://localhost:5000/chat', {
                        message: message,
                        session_id: sessionId
                    });

                    const { response: botResponse, verses } = response.data;
                    conversation.push({ sender: 'bot', text: botResponse, verses: verses || [] });
                    addMessageToChat('bot', botResponse, verses);

                    // Save conversation to local storage
                    localStorage.setItem(sessionId, JSON.stringify(conversation));
                } catch (error) {
                    addMessageToChat('bot', 'Sorry, something went wrong. Please try again.');
                    console.error(error);
                }
            }
        }

        // Handle Enter key press
        userInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') sendMessage();
        });

        // Initialize conversation
        displayConversation();
    </script>
</body>
</html>
        """
    except Exception as e:
        return f"Error loading interface: {str(e)}"

@app.route('/chat', methods=['POST'])
def chat():
    """Handle chat messages"""
    try:
        data = request.get_json()
        user_message = data.get('message', '')
        session_id = data.get('session_id', 'default')
        
        if not user_message:
            return jsonify({'error': 'No message provided'}), 400
        
        # Get PDF context if available
        pdf_context = pdf_contents.get(session_id, None)
        
        # Check if user is asking for Bible verses specifically
        verses = []
        if any(word in user_message.lower() for word in ['verse', 'scripture', 'bible verse', 'passage']):
            # Extract topic for verse search
            search_terms = re.sub(r'\b(verse|verses|scripture|bible|passage|about|on|find)\b', '', user_message.lower()).strip()
            if search_terms:
                verses = search_bible_verses(search_terms)
        
        # Check if user is asking for a study lesson
        if any(phrase in user_message.lower() for phrase in ['study lesson', 'lesson plan', 'bible study', 'create lesson']):
            # Extract topic
            topic_match = re.search(r'(study lesson|lesson plan|bible study).*(about|on|for)\s+(.+)', user_message.lower())
            if topic_match:
                topic = topic_match.group(3).strip()
                lesson_plan = generate_bible_study_lesson(topic)
                return jsonify({
                    'response': lesson_plan,
                    'verses': verses
                })
        
        # Generate AI response
        response = get_bible_response(user_message, session_id, pdf_context)
        
        return jsonify({
            'response': response,
            'verses': verses
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/upload_pdf', methods=['POST'])
def upload_pdf():
    """Handle PDF file uploads"""
    try:
        if 'pdf' not in request.files:
            return jsonify({'success': False, 'error': 'No PDF file provided'}), 400
        
        file = request.files['pdf']
        session_id = request.form.get('session_id', 'default')
        
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'}), 400
        
        if file and allowed_file(file.filename):
            # Save file temporarily
            filename = secure_filename(file.filename)
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{timestamp}_{filename}"
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
            
            # Extract text from PDF
            text_content = extract_text_from_pdf(filepath)
            
            # Clean up the temporary file
            os.remove(filepath)
            
            if text_content:
                # Store PDF content for this session
                pdf_contents[session_id] = text_content
                return jsonify({'success': True, 'message': 'PDF processed successfully'})
            else:
                return jsonify({'success': False, 'error': 'Could not extract text from PDF'}), 400
        else:
            return jsonify({'success': False, 'error': 'Invalid file type. Please upload a PDF file.'}), 400
            
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/get_verses', methods=['POST'])
def get_verses():
    """Get Bible verses based on topic"""
    try:
        data = request.get_json()
        topic = data.get('topic', '')
        
        if not topic:
            return jsonify({'error': 'No topic provided'}), 400
        
        verses = search_bible_verses(topic)
        return jsonify({'verses': verses})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/generate_lesson', methods=['POST'])
def generate_lesson():
    """Generate a Bible study lesson"""
    try:
        data = request.get_json()
        topic = data.get('topic', '')
        
        if not topic:
            return jupytext({'error': 'No topic provided'}), 400
        
        lesson = generate_bible_study_lesson(topic)
        return jsonify({'lesson': lesson})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    print("Bible Study Chatbot starting...")
    print(f"Uploads folder: {os.path.abspath(UPLOAD_FOLDER)}")
    app.run(debug=True, host='0.0.0.0', port=5000)