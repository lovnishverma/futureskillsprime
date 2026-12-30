# FutureSkills PRIME - NIELIT Chandigarh Nomination System

[![Live Demo](https://img.shields.io/badge/Live_Website-futureskillsprime.onrender.com-blue?style=for-the-badge&logo=google-chrome)](https://futureskillsprime.onrender.com/)
[![Python](https://img.shields.io/badge/Python-3.10+-yellow?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-Web_Framework-black?style=for-the-badge&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![MongoDB](https://img.shields.io/badge/MongoDB-Database-47A248?style=for-the-badge&logo=mongodb&logoColor=white)](https://www.mongodb.com/)
[![Cloudinary](https://img.shields.io/badge/Cloudinary-Cloud_Storage-3448C5?style=for-the-badge&logo=cloudinary&logoColor=white)](https://cloudinary.com/)
[![Google Apps Script](https://img.shields.io/badge/Apps_Script-Automated_Emails-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://script.google.com/)

A complete web-based nomination and registration portal developed for the **FutureSkills PRIME** initiative by **NIELIT Chandigarh**. The platform allows government officials and participants to register for emerging technology training programs (such as Big Data & Data Science and AR/VR), seamlessly generating standardized PDF and DOCX nomination forms from their submissions.

## Features

- **Dynamic Landing Page**: Detailed information on courses, speakers, and the FutureSkills PRIME program.
- **Dynamic Course Scheduling**: Administrators can dynamically configure multiple simultaneous batches for courses with custom start/end dates via the `/admin/dates` panel.
- **Automated Batch Expiry & Enrollment Guard**: Batches whose dates have passed are automatically hidden from the public "Ongoing Courses" banner and nomination dropdowns in real-time. Strict dual-layer (client-side + server-side) validation prevents users from selecting or enrolling in expired course batches.
- **Indian Standard Time (IST) Engine**: Built-in support for `Asia/Kolkata` (UTC+05:30) timezone ensures precise date calculations, batch validation, submission timestamps, and document date stamps regardless of the server's global hosting region.
- **Cohort WhatsApp Integration**: Participants are automatically provided with the exact WhatsApp group link corresponding to their uniquely selected course batch upon successful submission.
- **Online Nomination Form**: Interactive, multi-step form to collect participant details, educational qualifications, professional experience, and Institute details. Features an integrated **Signature Pad** canvas for Bootcamp applicants, allowing them to draw their signature via mouse/touch or upload an image directly during submission.
- **100% Cloud-Native Document Storage**: Secure handling of dynamically generated PDFs and images. All final generated nomination PDFs and captured signatures/photos are uploaded directly to **Cloudinary**, making the application entirely stateless and resilient to ephemeral server restarts.
- **Automated Document Generation**: Automatically injects form data into an official DOCX template and generates a polished, 1-page print-ready PDF using ReportLab that perfectly mimics the official grid layout. Form formatting mathematically scales user-uploaded signatures to precisely fit document constraints without layout spillovers.
- **Automated Email Notifications**: Automatically dispatches confirmation emails, follow-ups, and generated PDF attachments directly to participants using a custom **Google Apps Script HTTP API** to securely bypass cloud server SMTP blocks.
- **Participant Dashboard & Search**: Generates a unique tracking token for each submission. Participants can search via Aadhar, Phone, Email, or Token. The system intelligently retrieves **multiple applications** if a user has applied for more than one track, presenting them in a consolidated dashboard where they can preview and download their DOCX and PDF documents.
- **Advanced Admin Portal**: A secure dashboard (`/admin`) powered by DataTables that allows administrators to:
  - Instantly Search, Sort, and Paginate through all submitted nominations.
  - Filter applications by Track, Level, Batch Date, or Completion Status (Completed vs Incomplete).
  - Manage **Course Dates** and WhatsApp Links.
  - Edit or reassign participant batches with instant PDF regeneration.
  - Manually mark nominations as complete.
  - Export all data to a CSV file.
  - **Download All PDFs (ZIP)**: Generates and packages every individual PDF submission into a downloadable `.zip` archive.
  - **Download All DOCXs (ZIP)**: Generates and packages every editable DOCX submission into a downloadable `.zip` archive.
  - **Merged Filtered PDF & Async Merged Filtered DOCX**: Generate a single merged PDF or merged DOCX for any filtered batch. Large merged DOCX exports run in a background thread with a live progress bar (`/admin/docx/status/<job_id>`) and automatic download (`/admin/docx/download/<job_id>`), preventing Gunicorn 30s timeouts and out-of-memory errors.
  - **Fast, Low-Memory Document Pipeline**: Strips and caches bulky embedded fonts from the GOT Word template in memory (4.78 MB → ~29.5 KB) and fetches images in chunked parallel batches using Cloudinary server-side resizing.
  - Safely **Delete All Nominations** with strict confirmation locks, or delete individual entries.

## Tech Stack

- **Backend**: Python, Flask, `requests` (for HTTP API interactions)
- **Database**: MongoDB (via `pymongo`)
- **Cloud Storage**: Cloudinary (for secure storage of photos and signatures)
- **Document Processing**: `python-docx` & `docxcompose` (for Word document generation and merging), `reportlab` & `pypdf` (for PDF generation), `zipfile` (for bulk archives)
- **Image Processing**: `Pillow` (PIL) for intelligent aspect-ratio constraint resizing
- **Frontend**: HTML5, Vanilla JavaScript, CSS3 (Custom responsive design with modern styling), jQuery + DataTables (Admin Panel), `signature_pad` (Digital Signature Capture)

## Directory Structure

```text
.
├── .env                        # Environment variables (Create this file locally)
├── app.py                      # Main Flask application entry point
├── requirements.txt            # Python dependencies for deployment
├── docxtemplates/
│   ├── GOT_Nomination_Form.docx      # Base Word template for GOT documents
│   └── Bootcamp_Nomination_Form.docx # Base Word template for Bootcamp documents
├── models/
│   └── database.py             # MongoDB client and collections (nielit_db)
├── routes/
│   ├── public.py               # Public routes (landing, form, search, downloads)
│   └── admin.py                # Admin dashboard, exports, and async merged DOCX job
├── services/
│   ├── document.py             # DOCX (with font-stripped template cache) & PDF generation
│   ├── media.py                # Cloudinary upload & resized parallel image prefetching
│   ├── email_service.py        # Google Apps Script email notifications
│   ├── helpers.py              # IST timezone, date formatting, and batch helpers
│   └── zip_generator.py        # Background PDF/DOCX ZIP archive generator
├── static/                     # Static assets (CSS, images, logos, exports)
├── templates/
│   ├── index.html              # Main landing page, speakers, key personnel, and form
│   ├── success.html            # Success page with PDF/DOCX download links
│   ├── search.html             # Multi-record search dashboard for applicants
│   ├── admin_login.html        # Admin authentication page
│   ├── admin.html              # Admin dashboard
│   ├── admin_dates.html        # Batch schedule management
│   ├── admin_edit_batch.html   # Reassign participant batch
│   └── 404.html                # Custom 404 page
└── README.md                   # Project documentation
```

## Local Setup & Installation

### 1. Prerequisites

Ensure you have **Python 3.10+** installed. You will also need access to a MongoDB cluster (like MongoDB Atlas) and a Cloudinary account.

### 2. Install Dependencies

Install the required Python packages using pip:

```bash
pip install -r requirements.txt
```

### 3. Environment Variables

Create a `.env` file in the root directory and configure it with your credentials:

```env
FLASK_SECRET_KEY=your_secret_key_here
ADMIN_PASSWORD=nielit@admin
CLOUDINARY_API_KEY=your_cloudinary_api_key
CLOUDINARY_API_SECRET=your_cloudinary_api_secret
MONGO_URI=your_mongo_connection_string
DELETE_ALL_PASSWORD=youpassword
```

### 4. Running the Application

Run the application locally using Python:

```bash
python app.py
```

The application will start on `http://127.0.0.1:5000/`. 
- The public nomination form is available at `/`
- The admin dashboard is available at `/admin`

## Deploying on Render

To deploy this Flask application live to the internet using [Render.com](https://render.com), follow these steps:

### 1. Prepare your Repository
Make sure all your files (including `requirements.txt`) are pushed to a GitHub, GitLab, or Bitbucket repository.

### 2. Create a Web Service on Render
1. Log in to Render and click **New +** > **Web Service**.
2. Connect your GitHub/GitLab repository.
3. Configure the following settings:
   - **Name**: `futureskillsprime`
   - **Environment**: `Python`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn app:app`

### 3. Set Environment Variables
In the Render dashboard under your Web Service settings, go to the **Environment** tab and add the variables from your `.env` file:
- `FLASK_SECRET_KEY` (Set a strong random string)
- `ADMIN_PASSWORD`
- `CLOUDINARY_API_KEY`
- `CLOUDINARY_API_SECRET`
- `MONGO_URI`
- `DELETE_ALL_PASSWORD`

### 4. Deploy
Click **Deploy**. Render will automatically build your environment, install the dependencies, and launch your Flask app using `gunicorn`. Once the deployment is live, your application will be accessible via a `*.onrender.com` URL.

## License

&copy; 2027 NIELIT Chandigarh &mdash; FutureSkills PRIME. All rights reserved. 
An Initiative by Ministry of Electronics and Information Technology (MeitY), Government of India.
