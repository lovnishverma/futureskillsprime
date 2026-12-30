import csv
import io
import zipfile
import re
from io import BytesIO
from flask import Blueprint, request, session, flash, redirect, url_for, render_template, send_file, current_app, abort
import os
from datetime import datetime
from bson.objectid import ObjectId
from pypdf import PdfWriter, PdfReader
from docx import Document
from docxcompose.composer import Composer
import cloudinary
import cloudinary.uploader

import logging
from models.database import get_db, get_config_col
from services.document import generate_pdf, generate_docx, build_docx, row_to_form_data, DOCX_TEMPLATE
from services.media import prefetch_images
from services.zip_generator import trigger_background_zip
from services.helpers import is_batch_active, fmt_course_dates, get_ist_now, get_ist_date

admin_bp = Blueprint('admin', __name__)

def build_admin_query(args):
    search_query = args.get("search", "").strip()
    track_filter = args.get("track", "").strip()
    level_filter = args.get("level", "").strip()
    batch_filter = args.get("batch_date", "").strip()
    tab = args.get("tab", "all")

    and_conditions = []

    if search_query:
        and_conditions.append({
            "$or": [
                {"name": {"$regex": search_query, "$options": "i"}},
                {"aadhar": {"$regex": search_query, "$options": "i"}},
                {"contact": {"$regex": search_query, "$options": "i"}},
                {"email": {"$regex": search_query, "$options": "i"}},
                {"token": {"$regex": search_query, "$options": "i"}},
                {"organisation": {"$regex": search_query, "$options": "i"}}
            ]
        })
        
    if track_filter:
        and_conditions.append({"track": track_filter})
    if level_filter:
        and_conditions.append({"level": level_filter})
    if batch_filter:
        and_conditions.append({"course_start_date": batch_filter})
        
    if tab == "completed" or args.get("completed"):
        and_conditions.append({
            "$or": [
                {"level": {"$regex": "^bootcamp$", "$options": "i"}, "sign_url": {"$nin": [None, ""]}},
                {"level": {"$not": {"$regex": "^bootcamp$", "$options": "i"}}, "photo_url": {"$nin": [None, ""]}, "sign_url": {"$nin": [None, ""]}},
                {"manual_completed": True}
            ]
        })

    if and_conditions:
        return {"$and": and_conditions}
    return {}


@admin_bp.route("/admin/dates", methods=["GET", "POST"])
def admin_dates():
    if not session.get("admin"):
        return redirect(url_for('admin.admin'))
    
    config_col = get_config_col()
    courses = {
        "ARVR_Basic": "GOT – AR & VR (Basic)",
        "ARVR_Advanced": "GOT – AR & VR (Advanced)",
        "ARVR_Bootcamp": "Bootcamp – AR & VR",
        "BDDS_Basic": "GOT – Big Data & Data Science (Basic)",
        "BDDS_Advanced": "GOT – Big Data & Data Science (Advanced)",
        "BDDS_Bootcamp": "Bootcamp – Big Data & Data Science"
    }

    if request.method == "POST":
        updates = {}
        for key in courses.keys():
            starts = request.form.getlist(f"{key}_start[]")
            ends = request.form.getlist(f"{key}_end[]")
            was = request.form.getlist(f"{key}_wa[]")
            gfs = request.form.getlist(f"{key}_gf[]")
            batches = []
            for s, e, w, gf_val in zip(starts, ends, was, gfs):
                if s and e:
                    batches.append({"start": s, "end": e, "wa": w, "gf": gf_val})
            updates[key] = batches
        
        config_col.update_one({"_id": "course_dates"}, {"$set": updates}, upsert=True)
        flash("Course dates updated successfully.", "success")
        return redirect(url_for('admin.admin_dates'))

    doc = config_col.find_one({"_id": "course_dates"}) or {}
    today_str = get_ist_date().strftime("%Y-%m-%d")
    return render_template("admin_dates.html", courses=courses, config_dates=doc, today_str=today_str)

@admin_bp.route("/admin", methods=["GET", "POST"])
def admin():
    if request.method == "POST":
        pwd = request.form.get("password", "")
        if pwd == current_app.config["ADMIN_PASSWORD"]:
            session["admin"] = True
            return redirect(url_for('admin.admin'))
        flash("Wrong password.", "error")
    if not session.get("admin"):
        return render_template("admin_login.html")

    db = get_db()
    
    try:
        page = int(request.args.get("page", 1))
    except ValueError:
        page = 1
        
    try:
        limit = int(request.args.get("limit", 50))
    except ValueError:
        limit = 50

    search_query = request.args.get("search", "").strip()
    track_filter = request.args.get("track", "").strip()
    level_filter = request.args.get("level", "").strip()
    batch_filter = request.args.get("batch_date", "").strip()
    tab = request.args.get("tab", "all")

    query = build_admin_query(request.args)
    total_records = db.count_documents(query)

    # Need counts for the tabs separately
    base_args = dict(request.args)
    base_args["tab"] = "all"
    all_count = db.count_documents(build_admin_query(base_args))
    
    comp_args = dict(request.args)
    comp_args["tab"] = "completed"
    completed_count = db.count_documents(build_admin_query(comp_args))

    total_pages = (total_records + limit - 1) // limit
    
    if page < 1:
        page = 1
    elif page > total_pages and total_pages > 0:
        page = total_pages

    skip = (page - 1) * limit

    sort_by = request.args.get("sort_by", "newest")
    if sort_by == "oldest":
        sort_args = [("submitted_at", 1)]
    elif sort_by == "name_asc":
        sort_args = [("name", 1)]
    elif sort_by == "name_desc":
        sort_args = [("name", -1)]
    else:
        sort_args = [("submitted_at", -1)]

    rows = list(db.find(query).sort(sort_args).skip(skip).limit(limit))
    for r in rows:
        r["id"] = str(r["_id"])
        
    tracks = db.distinct("track")
    levels = db.distinct("level")
    batch_dates = db.distinct("course_start_date")
    
    # Global Analytics KPIs
    total_all_nominations = db.count_documents({})
    completed_global_query = {
        "$or": [
            {"level": {"$regex": "^bootcamp$", "$options": "i"}, "sign_url": {"$nin": [None, ""]}},
            {"level": {"$not": {"$regex": "^bootcamp$", "$options": "i"}}, "photo_url": {"$nin": [None, ""]}, "sign_url": {"$nin": [None, ""]}},
            {"manual_completed": True}
        ]
    }
    total_completed_all = db.count_documents(completed_global_query)
    total_pending_all = max(0, total_all_nominations - total_completed_all)
    
    today_ist_prefix = get_ist_date().strftime("%Y-%m-%d")
    total_today = db.count_documents({"submitted_at": {"$regex": f"^{today_ist_prefix}"}})
    
    analytics = {
        "total_nominations": total_all_nominations,
        "completed": total_completed_all,
        "pending": total_pending_all,
        "today_submissions": total_today
    }

    config_col = get_config_col()
    export_links = config_col.find_one({"_id": "export_links"}) or {} if config_col is not None else {}

    return render_template(
        "admin.html", 
        rows=rows, 
        page=page, 
        total_pages=total_pages, 
        total_records=total_records,
        all_count=all_count,
        completed_count=completed_count,
        analytics=analytics,
        search_query=search_query,
        track_filter=track_filter,
        level_filter=level_filter,
        batch_filter=batch_filter,
        tab=tab,
        sort_by=sort_by,
        tracks=[t for t in tracks if t],
        levels=[l for l in levels if l],
        batch_dates=[b for b in batch_dates if b],
        limit=limit,
        export_links=export_links
    )


@admin_bp.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for('admin.admin'))


@admin_bp.route("/admin/csv")
def admin_csv():
    if not session.get("admin"):
        abort(403)
    db = get_db()
    query = build_admin_query(request.args)
    
    sort_by = request.args.get("sort_by", "newest")
    if sort_by == "oldest":
        sort_args = [("submitted_at", 1)]
    elif sort_by == "name_asc":
        sort_args = [("name", 1)]
    elif sort_by == "name_desc":
        sort_args = [("name", -1)]
    else:
        sort_args = [("submitted_at", -1)]
        
    rows = list(db.find(query).sort(sort_args))
    for r in rows:
        r["id"] = str(r["_id"])
    if not rows:
        flash("No submissions yet.", "warning")
        return redirect(url_for('admin.admin'))

    import csv
    buf = io.StringIO()
    for r in rows:
        r.pop("_id", None)
    cols = list(rows[0].keys())
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    buf.seek(0)
    ts = get_ist_now().strftime("%Y-%m-%d_%H-%M")
    return send_file(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"NIELIT_Nominations_{ts}.csv",
    )


@admin_bp.route("/admin/pdf/<string:row_id>")
def admin_pdf_single(row_id):
    if not session.get("admin"):
        abort(403)
    db = get_db()
    row = db.find_one({"_id": ObjectId(row_id)})
    if not row:
        abort(404)
    form_data = row_to_form_data(row)
    pdf_buf = generate_pdf(form_data)
    safe_name = re.sub(r"[^a-zA-Z0-9_\-]", "_",
                       row.get("name") or "Nomination")
    return send_file(pdf_buf, mimetype="application/pdf", as_attachment=True,
                     download_name=f"Nomination_{safe_name}.pdf")


@admin_bp.route("/admin/pdf/all")
def admin_pdf_all():
    if not session.get("admin"):
        abort(403)
    db = get_db()
    
    query = build_admin_query(request.args)
    
    sort_by = request.args.get("sort_by", "newest")
    if sort_by == "oldest":
        sort_args = [("submitted_at", 1)]
    elif sort_by == "name_asc":
        sort_args = [("name", 1)]
    elif sort_by == "name_desc":
        sort_args = [("name", -1)]
    else:
        sort_args = [("submitted_at", 1)]
        
    rows = list(db.find(query).sort(sort_args))
    if not rows:
        flash("No submissions yet.", "warning")
        return redirect(url_for('admin.admin'))

    writer = PdfWriter()
    for row in rows:
        form_data = row_to_form_data(row)
        pdf_buf = generate_pdf(form_data)
        reader = PdfReader(pdf_buf)
        for page in reader.pages:
            writer.add_page(page)

    out_buf = BytesIO()
    writer.write(out_buf)
    out_buf.seek(0)
    ts = get_ist_now().strftime("%Y-%m-%d_%H-%M")
    return send_file(out_buf, mimetype="application/pdf", as_attachment=True,
                     download_name=f"All_Nominations_{ts}.pdf")



def _write_docx_job_status(status_path, data):
    tmp_path = status_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        import json
        json.dump(data, f)
    os.replace(tmp_path, status_path)


def _run_merged_docx_job(job_id, form_data_list, exports_dir, filename, status_path):
    import gc
    import time
    out_path = os.path.join(exports_dir, filename)
    total = len(form_data_list)
    done = 0
    failed = 0
    master = None
    chunk_size = 10

    try:
        # Clean up merged exports older than 1 hour
        now = time.time()
        for entry in os.listdir(exports_dir):
            if entry.startswith("merged_") and (entry.endswith(".docx") or entry.endswith(".json")):
                full = os.path.join(exports_dir, entry)
                if os.path.abspath(full) == os.path.abspath(status_path):
                    continue
                try:
                    if now - os.path.getmtime(full) > 3600:
                        os.remove(full)
                except OSError:
                    pass

        for i in range(0, total, chunk_size):
            chunk = form_data_list[i:i + chunk_size]
            url_targets = []
            for _, fd in chunk:
                if fd.get("photo_url"):
                    url_targets.append((fd["photo_url"], (250, 250)))
                if fd.get("sign_url"):
                    url_targets.append((fd["sign_url"], (300, 100)))
            image_cache = prefetch_images(url_targets, max_workers=6, timeout=10)

            for row_id_str, form_data in chunk:
                try:
                    doc = build_docx(form_data, image_cache=image_cache)
                    if master is None:
                        master = Composer(doc)
                    else:
                        master.append(doc)
                except Exception as e:
                    failed += 1
                    logging.exception(f"Failed to merge DOCX for row {row_id_str}: {e}")
                done += 1

            image_cache.clear()
            del image_cache
            gc.collect()

            _write_docx_job_status(status_path, {
                "status": "running",
                "done": done,
                "total": total,
                "failed": failed,
                "filename": filename,
                "error": None,
            })

        if master is None:
            _write_docx_job_status(status_path, {
                "status": "error",
                "done": done,
                "total": total,
                "failed": failed,
                "filename": filename,
                "error": "No documents could be generated.",
            })
            return

        master.save(out_path)
        del master
        gc.collect()

        _write_docx_job_status(status_path, {
            "status": "done",
            "done": done,
            "total": total,
            "failed": failed,
            "filename": filename,
            "error": None,
        })
    except Exception as e:
        logging.exception(f"Merged DOCX job {job_id} failed: {e}")
        _write_docx_job_status(status_path, {
            "status": "error",
            "done": done,
            "total": total,
            "failed": failed,
            "filename": filename,
            "error": str(e),
        })


@admin_bp.route("/admin/docx/all")
def admin_docx_all():
    if not session.get("admin"):
        abort(403)
    import threading
    import uuid
    db = get_db()

    query = build_admin_query(request.args)

    sort_by = request.args.get("sort_by", "newest")
    if sort_by == "oldest":
        sort_args = [("submitted_at", 1)]
    elif sort_by == "name_asc":
        sort_args = [("name", 1)]
    elif sort_by == "name_desc":
        sort_args = [("name", -1)]
    else:
        sort_args = [("submitted_at", 1)]

    rows = list(db.find(query).sort(sort_args))
    if not rows:
        flash("No submissions yet.", "warning")
        return redirect(url_for('admin.admin'))

    form_data_list = [(str(row.get("_id")), row_to_form_data(row)) for row in rows]
    job_id = uuid.uuid4().hex[:12]
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exports_dir = os.path.join(base_dir, "static", "exports")
    os.makedirs(exports_dir, exist_ok=True)

    ts = get_ist_now().strftime("%Y-%m-%d_%H-%M")
    filename = f"merged_{job_id}_All_Nominations_{ts}.docx"
    status_path = os.path.join(exports_dir, f"merged_{job_id}.json")
    _write_docx_job_status(status_path, {
        "status": "running",
        "done": 0,
        "total": len(form_data_list),
        "failed": 0,
        "filename": filename,
        "error": None,
    })

    t = threading.Thread(
        target=_run_merged_docx_job,
        args=(job_id, form_data_list, exports_dir, filename, status_path),
        daemon=True,
    )
    t.start()

    status_url = url_for('admin.admin_docx_status', job_id=job_id)
    download_url = url_for('admin.admin_docx_download', job_id=job_id)
    admin_url = url_for('admin.admin')
    total = len(form_data_list)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Preparing Merged DOCX...</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #f3f4f6; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; color: #111827; }}
    .card {{ background: #fff; padding: 2rem; border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.08); max-width: 440px; width: 90%; text-align: center; }}
    .bar-wrap {{ background: #e5e7eb; border-radius: 999px; height: 12px; overflow: hidden; margin: 1.25rem 0 0.75rem; }}
    .bar {{ background: #2563eb; height: 100%; width: 2%; transition: width 0.4s ease; }}
    .muted {{ color: #6b7280; font-size: 0.9rem; }}
    .btn {{ display: inline-block; margin-top: 1rem; padding: 0.6rem 1.2rem; background: #2563eb; color: #fff; text-decoration: none; border-radius: 8px; font-weight: 500; }}
    .btn-sec {{ background: #e5e7eb; color: #374151; margin-left: 0.5rem; }}
  </style>
</head>
<body>
  <div class="card">
    <h2 id="title">Preparing Merged DOCX</h2>
    <p class="muted" id="msg">Processing 0 / {total} forms...</p>
    <div class="bar-wrap"><div class="bar" id="bar"></div></div>
    <p class="muted" id="sub">Your download will start automatically when ready.</p>
    <div id="actions" style="display:none;">
      <a class="btn" id="dlBtn" href="{download_url}">Download DOCX</a>
      <a class="btn btn-sec" href="{admin_url}">Back to Admin</a>
    </div>
  </div>
  <script>
    async function poll() {{
      try {{
        const res = await fetch("{status_url}");
        const data = await res.json();
        const pct = data.total ? Math.round((data.done / data.total) * 100) : 0;
        document.getElementById("bar").style.width = Math.max(2, pct) + "%";
        document.getElementById("msg").textContent = "Processing " + data.done + " / " + data.total + " forms (" + pct + "%)...";
        if (data.status === "done") {{
          document.getElementById("title").textContent = "Ready!";
          document.getElementById("sub").textContent = "Starting download..." + (data.failed ? " (" + data.failed + " skipped)" : "");
          document.getElementById("actions").style.display = "block";
          window.location.href = "{download_url}";
          return;
        }}
        if (data.status === "error") {{
          document.getElementById("title").textContent = "Generation Failed";
          document.getElementById("sub").textContent = data.error || "Unknown error";
          document.getElementById("actions").style.display = "block";
          document.getElementById("dlBtn").style.display = "none";
          return;
        }}
      }} catch (e) {{}}
      setTimeout(poll, 2000);
    }}
    poll();
  </script>
</body>
</html>"""


@admin_bp.route("/admin/docx/status/<string:job_id>")
def admin_docx_status(job_id):
    if not session.get("admin"):
        abort(403)
    if not re.fullmatch(r"[a-f0-9]{12}", job_id):
        abort(400)
    import json
    from flask import jsonify
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    status_path = os.path.join(base_dir, "static", "exports", f"merged_{job_id}.json")
    if not os.path.exists(status_path):
        return jsonify({"status": "error", "error": "Job not found or expired."}), 404
    with open(status_path, "r", encoding="utf-8") as f:
        return jsonify(json.load(f))


@admin_bp.route("/admin/docx/download/<string:job_id>")
def admin_docx_download(job_id):
    if not session.get("admin"):
        abort(403)
    if not re.fullmatch(r"[a-f0-9]{12}", job_id):
        abort(400)
    import json
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exports_dir = os.path.join(base_dir, "static", "exports")
    status_path = os.path.join(exports_dir, f"merged_{job_id}.json")
    if not os.path.exists(status_path):
        abort(404)
    with open(status_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("status") != "done":
        abort(409)
    filename = os.path.basename(data.get("filename", ""))
    file_path = os.path.join(exports_dir, filename)
    if not os.path.exists(file_path):
        abort(404)
    download_name = re.sub(r"^merged_[a-f0-9]{12}_", "", filename)
    return send_file(
        file_path,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        as_attachment=True,
        download_name=download_name,
    )


@admin_bp.route("/admin/delete_all", methods=["POST"])
def admin_delete_all():
    if not session.get("admin"):
        abort(403)
        
    pwd = request.form.get("delete_password", "")
    expected_pwd = os.environ.get("DELETE_ALL_PASSWORD", "rccrcc")
    if pwd != expected_pwd:
        flash("Incorrect password to delete all.", "error")
        return redirect(url_for('admin.admin'))

    db = get_db()
    db.delete_many({})
    flash("All nominations deleted successfully.", "success")
    return redirect(url_for('admin.admin'))


@admin_bp.route("/admin/zip_pdfs")
def admin_zip_pdfs():
    if not session.get("admin"):
        abort(403)
        
    completed_only = bool(request.args.get("completed"))
    trigger_background_zip("pdf", completed_only)
    
    flash("PDF ZIP generation started in the background. Refresh this page in a few minutes to see the download link in the sidebar.", "success")
    return redirect(url_for('admin.admin'))


@admin_bp.route("/admin/zip_docxs")
def admin_zip_docxs():
    if not session.get("admin"):
        abort(403)
        
    completed_only = bool(request.args.get("completed"))
    trigger_background_zip("docx", completed_only)
    
    flash("DOCX ZIP generation started in the background. Refresh this page in a few minutes to see the download link in the sidebar.", "success")
    return redirect(url_for('admin.admin'))


@admin_bp.route("/admin/delete/<string:row_id>", methods=["POST"])
def admin_delete(row_id):
    if not session.get("admin"):
        abort(403)
    db = get_db()
    try:
        obj_id = ObjectId(row_id)
    except Exception:
        abort(400)
    row = db.find_one({"_id": obj_id})
    if row:
        db.delete_one({"_id": obj_id})
    flash("Entry deleted.", "success")
    return redirect(url_for('admin.admin'))


@admin_bp.route("/admin/send_reminder/<string:row_id>", methods=["POST"])
def admin_send_reminder(row_id):
    if not session.get("admin"):
        abort(403)
    db = get_db()
    try:
        obj_id = ObjectId(row_id)
    except Exception:
        abort(400)
    
    row = db.find_one({"_id": obj_id})
    if not row:
        flash("Record not found.", "error")
        return redirect(url_for('admin.admin'))
        
    from services.email_service import send_incomplete_reminder_email_async
    
    # Needs pdf_bytes for the reminder!
    # Let's generate it synchronously before dispatching the background thread.
    form_data = row_to_form_data(row)
    pdf_buf = generate_pdf(form_data)
    
    course_name = f"{row.get('track')} - {row.get('level')}"
    try:
        send_incomplete_reminder_email_async(
            to_email=row.get("email"),
            whatsapp_link=row.get("whatsapp_link"),
            course_name=course_name,
            pdf_bytes=pdf_buf.getvalue()
        )
        flash(f"Reminder email sent to {row.get('name')}.", "success")
    except Exception as e:
        flash(f"Failed to send reminder email: {e}", "error")
        
    return redirect(request.referrer or url_for('admin.admin'))


@admin_bp.route("/admin/edit_batch/<row_id>", methods=["GET", "POST"])
def admin_edit_batch(row_id):
    if not session.get("admin"):
        return redirect(url_for('admin.admin'))

    db = get_db()
    try:
        obj_id = ObjectId(row_id)
    except Exception:
        abort(400)
        
    row = db.find_one({"_id": obj_id})
    if not row:
        flash("Record not found.", "error")
        return redirect(url_for('admin.admin'))

    config_col = get_config_col()
    course_dates_doc = config_col.find_one({"_id": "course_dates"}) or {}
    
    track = row.get("track", "")
    level = row.get("level", "")
    key = f"{track}_{level}"
    
    batches = course_dates_doc.get(key, [])
    if isinstance(batches, dict):
        batches = [batches] if batches.get("start") else []
        
    valid_batches = []
    for idx, b in enumerate(batches):
        start = b.get("start")
        end = b.get("end")
        wa = b.get("wa", "")
        if start and end:
            active = is_batch_active(end)
            status_text = " (Active)" if active else " (Ended)"
            valid_batches.append({
                "index": idx,
                "start": start,
                "end": end,
                "wa": wa,
                "active": active,
                "status_text": status_text
            })

    if request.method == "POST":
        new_batch_index_str = request.form.get("new_batch_index")
        if not new_batch_index_str or not new_batch_index_str.isdigit():
            flash("Invalid batch selection.", "error")
            return redirect(request.url)
            
        b_idx = int(new_batch_index_str)
        if b_idx >= len(valid_batches):
            flash("Selected batch is out of range.", "error")
            return redirect(request.url)
            
        b = valid_batches[b_idx]
        
        # Update MongoDB
        row["course_start_date"] = b["start"]
        row["course_end_date"] = b["end"]
        row["whatsapp_link"] = b["wa"]
        row["batch_index"] = str(b_idx)
        
        # Regenerate PDF
        form_data = row_to_form_data(row)
        try:
            pdf_buf = generate_pdf(form_data)
            token = row.get("token")
            upload_result = cloudinary.uploader.upload(
                pdf_buf.getvalue(),
                resource_type="raw",
                public_id=f"nominations/nomination_{token}.pdf",
                invalidate=True
            )
            row["pdf_url"] = upload_result.get("secure_url", "")
        except Exception as e:
            flash(f"Batch updated in DB, but PDF regeneration failed: {e}", "warning")
            
        db.replace_one({"_id": obj_id}, row)
        flash(f"Batch successfully updated to {b['start']}. Document regenerated.", "success")
        return redirect(url_for('admin.admin'))

    row["id"] = str(row["_id"])
    return render_template("admin_edit_batch.html", row=row, valid_batches=valid_batches)


# ── Init & run ────────────────────────────────────────────────────────────────

@admin_bp.app_errorhandler(404)
def page_not_found(e):

    return render_template('404.html'), 404

@admin_bp.route("/admin/mark_completed/<string:row_id>", methods=["POST"])
def admin_mark_completed(row_id):
    if not session.get("admin"):
        abort(403)
    db = get_db()
    from bson.objectid import ObjectId
    try:
        obj_id = ObjectId(row_id)
        db.update_one({"_id": obj_id}, {"$set": {"manual_completed": True}})
        flash("Nomination marked as completed manually.", "success")
    except Exception as e:
        flash(f"Error marking as completed: {e}", "error")
    return redirect(url_for('admin.admin', tab='all'))
