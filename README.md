# CV Standardizer

An AI-powered desktop application that reads PDF CVs and automatically generates clean, professionally designed standardized CV documents using Google Gemini.

## What it does

- Accepts a folder of PDF CV files as input
- Sends each CV directly to Google Gemini for intelligent analysis
- Extracts: Name, Email, Skills, Education, Work Experience, Achievements, Certificates, Trainings, Publications
- Generates one professionally designed PDF per candidate with smart two-column layout
- Saves all extracted data into a combined JSON file

## Features

- Direct PDF analysis by Gemini AI — no text extraction needed
- Custom branded PDF output with your logo
- Smart column balancing — content distributed evenly between left and right
- Rounded skill tags layout for visual clarity
- Multi-page support with correct column continuity
- Automatic retry on API rate limits and server errors
- Simple Tkinter desktop UI — no browser, no server needed

## Tech Stack

| Tool | Purpose |
|---|---|
| Python 3.11+ | Core language |
| Google Gemini API | CV analysis and data extraction |
| ReportLab | PDF generation |
| PyMuPDF | PDF merging |
| Tkinter | Desktop UI |

## Setup

```bash
git clone https://github.com/yourusername/cv-standardizer.git
cd cv-standardizer
pip install -r requirements.txt
```

Add your Gemini API key(s) to `.env` (comma-separated for multiple keys):

```env
GEMINI_API_KEY=your_key_here,another_key_here
GEMINI_MODEL=gemini-2.5-flash
MAX_CV_TEXT_CHARS=25000
RETRY_MAX_ATTEMPTS=5
RETRY_INITIAL_WAIT=15
```

The scheduler selects the longest-idle ready credential with a 35-second per-key cooldown. Temporary server failures, timeouts and invalid credentials trigger bounded failover to other ready credentials. Rate-limit responses instead pause the pool and retry on the same credential; zero-quota responses are reported without trying to circumvent project limits. A 45-second HTTP timeout is used per SDK request (not a total CV deadline). A single key still works. Gemini quotas are per Google Cloud project, so keys in the same project share quota. Use only authorized credentials and respect the applicable project quotas.

Convert the custom font (one time only):

```bash
python convert_font.py
```

Run the app:

```bash
python run.py
```

## Browser version (local)

The browser dashboard uses FastAPI and a custom responsive HTML/CSS/JavaScript interface. No Node.js is required. It reuses the existing Gemini parser, key rotation and branded PDF renderer.

After pulling the latest changes, activate your virtual environment and install the updated requirements:

```powershell
python -m pip install -r requirements.txt
python web_run.py
```

Open **http://127.0.0.1:8000**. Your existing .env is used on the server. Upload up to 20 PDFs (10 MB per file, 60 MB per batch, 50 pages per PDF), review processing progress, and preview or download individual PDFs, JSON, or a combined ZIP. Each browser workspace has its own batch; the shared worker processes jobs sequentially. Completed results are temporary and expire after an hour (cleaned on subsequent requests); a new batch replaces the previous results. Restarting the server clears all results.

The desktop launcher remains available via `python run.py`.

This is a **local testing edition** bound to 127.0.0.1. Do not expose it publicly as-is. Before deployment, configure real authentication, HTTPS, production request/body limits, durable job handling if needed, and review candidate-data privacy and provider terms. For free-tier testing use fictional or properly anonymized documents. Never commit API keys.

## Output

```
output/
├── all_cvs.json
├── Candidate_One_CV.pdf
├── Candidate_Two_CV.pdf
└── Candidate_Three_CV.pdf
```

## License

MIT
