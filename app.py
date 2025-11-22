from __future__ import annotations

import json
import uuid
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Dict, List, Optional

from bson import ObjectId
from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from config import Config
from services.db import close_db, get_db
from utils import cert_gen
from utils.cert_gen import (
    bundle_certificates,
    ensure_default_templates,
    ensure_directories,
    generate_certificates,
    generate_preview,
    list_fonts,
    load_attendees,
    parse_mapping,
)
from utils.qrcode_utils import generate_qr_code


CERT_SESSION_KEY = "certificate_context"
CERTIFICATE_FIELDS = [
    {"key": "name", "label": "Participant Name"},
    {"key": "course", "label": "Course / Track"},
    {"key": "email", "label": "Email"},
    {"key": "certificate_number", "label": "Certificate Number"},
    {"key": "date", "label": "Certificate Date"},
    {"key": "event_name", "label": "Event Name"},
    {"key": "event_body", "label": "Event Description"},
    {"key": "signature_name", "label": "Signature Name"},
]
WINNER_FIELDS = [
    {"key": "name", "label": "Winner Name"},
    {"key": "course", "label": "Course / Department"},
    {"key": "rank", "label": "Rank"},
    {"key": "certificate_number", "label": "Certificate Number"},
    {"key": "date", "label": "Date"},
    {"key": "event_name", "label": "Event Name"},
    {"key": "signature_name", "label": "Signature Name"},
]


def create_app() -> Flask:
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.from_object(Config)

    initialise_storage(app)

    app.teardown_appcontext(close_db)
    register_routes(app)

    return app


def initialise_storage(app: Flask):
    upload_root: Path = app.config["UPLOAD_FOLDER"]
    template_dir: Path = app.config["TEMPLATE_UPLOAD_FOLDER"]
    excel_dir: Path = app.config["EXCEL_UPLOAD_FOLDER"]
    generated_dir: Path = app.config["CERTIFICATE_OUTPUT_FOLDER"]
    qr_dir: Path = app.config["QR_FOLDER"]
    preview_dir: Path = app.config["PREVIEW_FOLDER"]
    font_dir: Path = app.config["FONT_FOLDER"]

    ensure_directories(upload_root, template_dir, excel_dir, generated_dir, qr_dir, preview_dir, font_dir)

    with app.app_context():
        ensure_default_templates(template_dir)
        cert_gen.copy_default_fonts(font_dir, app.config["DEFAULT_FONTS"])
        create_indexes()


def create_indexes():
    db = get_db()
    db.users.create_index("email", unique=True)
    db.events.create_index("slug", unique=True)
    db.certificate_jobs.create_index("created_at")


def current_user():
    if "user" not in g:
        user_id = session.get("user_id")
        if not user_id:
            g.user = None
        else:
            g.user = get_db().users.find_one({"_id": ObjectId(user_id)})
    return g.user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash("Please sign in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user or user.get("role") != "admin":
            flash("Administrator access required.", "danger")
            return redirect(url_for("dashboard"))
        return view(*args, **kwargs)

    return wrapped


def resolve_template_path(app: Flask, filename: Optional[str]) -> Path:
    if not filename:
        raise FileNotFoundError("Template not found.")
    template_dir: Path = app.config["TEMPLATE_UPLOAD_FOLDER"]
    path = template_dir / filename
    if not path.exists():
        raise FileNotFoundError("Template not found.")
    return path


def resolve_font_path(app: Flask, font_name: Optional[str]) -> Path:
    if not font_name:
        raise FileNotFoundError("Font not specified.")
    fonts = list_fonts(app.config["FONT_FOLDER"], app.config["DEFAULT_FONTS"])
    for font in fonts:
        if font["name"] == font_name:
            return Path(font["file"])
    raise FileNotFoundError("Selected font is not available.")


def get_certificate_context() -> Dict[str, str]:
    return session.get(CERT_SESSION_KEY, {})


def update_certificate_context(**kwargs):
    context = get_certificate_context()
    context.update(kwargs)
    session[CERT_SESSION_KEY] = context


def clear_certificate_context():
    session.pop(CERT_SESSION_KEY, None)


def register_routes(app: Flask):
    @app.context_processor
    def inject_globals():
        return {"current_user": current_user(), "now": datetime.utcnow}

    @app.route("/healthz")
    def health():
        return jsonify({"status": "ok", "timestamp": datetime.utcnow().isoformat()})

    @app.route("/")
    def home():
        if current_user():
            return redirect(url_for("dashboard"))
        return redirect(url_for("login"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user():
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            designation = request.form.get("designation", "").strip()
            course = request.form.get("course", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")
            special_key = request.form.get("special_key", "").strip()

            if not all([name, designation, course, email, password, confirm_password]):
                flash("All fields are required.", "danger")
                return render_template("auth/register.html")

            if password != confirm_password:
                flash("Passwords do not match.", "danger")
                return render_template("auth/register.html")

            role = "admin" if special_key == app.config["ADMIN_SPECIAL_KEY"] else "student"

            db = get_db()
            if db.users.find_one({"email": email}):
                flash("An account with that email already exists.", "warning")
                return render_template("auth/register.html")

            db.users.insert_one(
                {
                    "name": name,
                    "designation": designation,
                    "course": course,
                    "email": email,
                    "password": generate_password_hash(password),
                    "role": role,
                    "created_at": datetime.utcnow(),
                }
            )
            flash("Account created successfully! You can now sign in.", "success")
            return redirect(url_for("login"))

        return render_template("auth/register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user():
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            db = get_db()
            user = db.users.find_one({"email": email})
            if not user or not check_password_hash(user["password"], password):
                flash("Invalid email or password.", "danger")
                return render_template("auth/login.html")

            session["user_id"] = str(user["_id"])
            flash("Welcome back!", "success")
            return redirect(url_for("dashboard"))

        return render_template("auth/login.html")

    @app.route("/logout")
    def logout():
        session.clear()
        flash("Signed out successfully.", "info")
        return redirect(url_for("login"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        user = current_user()
        db = get_db()
        event = db.events.find_one({"slug": "current"})

        agg_cursor = db.certificate_jobs.aggregate(
            [{"$group": {"_id": None, "total": {"$sum": "$count"}}}]
        )
        certificates_total = 0
        agg = list(agg_cursor)
        if agg:
            certificates_total = agg[0]["total"]

        stats = {
            "total_users": db.users.count_documents({}),
            "total_events": db.events.count_documents({}),
            "certificates_issued": certificates_total,
        }

        recent_jobs = list(
            db.certificate_jobs.find().sort("created_at", -1).limit(5)
        )

        template = "dashboard/admin.html" if user.get("role") == "admin" else "dashboard/student.html"
        return render_template(
            template,
            event=event,
            stats=stats,
            recent_jobs=recent_jobs,
        )

    @app.route("/events", methods=["GET", "POST"])
    @login_required
    def manage_events():
        db = get_db()
        event = db.events.find_one({"slug": "current"})
        user = current_user()

        if request.method == "POST":
            if user.get("role") != "admin":
                flash("Only administrators can update event details.", "danger")
                return redirect(url_for("manage_events"))

            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            date = request.form.get("date", "").strip()
            time = request.form.get("time", "").strip()
            location = request.form.get("location", "").strip()
            registration_link = request.form.get("registration_link", "").strip()

            if not all([title, description, date, time, location, registration_link]):
                flash("All fields are required to publish the event.", "danger")
                return redirect(url_for("manage_events"))

            qr_filename = f"qr_{uuid.uuid4().hex}.png"
            qr_path = app.config["QR_FOLDER"] / qr_filename
            generate_qr_code(registration_link, qr_path)

            event_data = {
                "slug": "current",
                "title": title,
                "description": description,
                "date": date,
                "time": time,
                "location": location,
                "registration_link": registration_link,
                "registration_qr": f"uploads/qr/{qr_filename}",
                "updated_at": datetime.utcnow(),
                "updated_by": user.get("name"),
            }
            db.events.update_one({"slug": "current"}, {"$set": event_data}, upsert=True)
            flash("Event details published successfully.", "success")
            return redirect(url_for("manage_events"))

        return render_template("events/manage.html", event=event, is_admin=user.get("role") == "admin")

    @app.route("/api/events/current")
    def api_current_event():
        event = get_db().events.find_one({"slug": "current"}, {"_id": 0})
        if not event:
            return jsonify({"message": "No event published yet."}), 404
        return jsonify(event)

    @app.route("/certificates", methods=["GET", "POST"])
    @login_required
    @admin_required
    def certificates():
        db = get_db()
        template_dir: Path = app.config["TEMPLATE_UPLOAD_FOLDER"]
        excel_dir: Path = app.config["EXCEL_UPLOAD_FOLDER"]
        generated_dir: Path = app.config["CERTIFICATE_OUTPUT_FOLDER"]
        preview_dir: Path = app.config["PREVIEW_FOLDER"]

        context = get_certificate_context()
        data_preview = []
        attendee_count = 0

        data_file_path = Path(context["data_file"]) if context.get("data_file") else None
        if data_file_path and data_file_path.exists():
            attendees = load_attendees(data_file_path)
            attendee_count = len(attendees)
            data_preview = attendees[:10]

        templates = ensure_default_templates(template_dir)
        fonts = list_fonts(app.config["FONT_FOLDER"], app.config["DEFAULT_FONTS"])

        if request.method == "POST":
            intent = request.form.get("intent")

            if intent == "upload_data":
                upload = request.files.get("data_file")
                if not upload:
                    flash("Please choose an Excel or CSV file.", "danger")
                    return redirect(url_for("certificates"))

                if not cert_gen.allowed_file(upload.filename, app.config["ALLOWED_DATA_EXTENSIONS"]):
                    flash("Unsupported data file format.", "danger")
                    return redirect(url_for("certificates"))

                filename = secure_filename(upload.filename)
                stored_name = f"data_{uuid.uuid4().hex}_{filename}"
                destination = excel_dir / stored_name
                upload.save(destination)

                update_certificate_context(data_file=str(destination), data_filename=filename)
                flash("Attendee data uploaded successfully.", "success")
                return redirect(url_for("certificates"))

            if intent == "upload_template":
                template_upload = request.files.get("template_file")
                if not template_upload:
                    flash("Select a template image to upload.", "danger")
                    return redirect(url_for("certificates"))

                if not cert_gen.allowed_file(template_upload.filename, app.config["ALLOWED_TEMPLATE_EXTENSIONS"]):
                    flash("Only PNG or JPG templates are allowed.", "danger")
                    return redirect(url_for("certificates"))

                filename = secure_filename(template_upload.filename)
                stored_name = f"template_{uuid.uuid4().hex}_{filename}"
                destination = template_dir / stored_name
                template_upload.save(destination)

                flash("Template uploaded successfully.", "success")
                return redirect(url_for("certificates"))

            if intent in {"generate_preview", "generate_certificates"}:
                if not data_file_path or not data_file_path.exists():
                    flash("Upload attendee data before generating certificates.", "danger")
                    return redirect(url_for("certificates"))

                template_filename = request.form.get("template_filename")
                try:
                    template_path = resolve_template_path(app, template_filename)
                except (FileNotFoundError, TypeError):
                    flash("Select a valid template.", "danger")
                    return redirect(url_for("certificates"))

                font_name = request.form.get("font_name")
                try:
                    font_path = resolve_font_path(app, font_name)
                except FileNotFoundError:
                    flash("Select a valid font.", "danger")
                    return redirect(url_for("certificates"))

                try:
                    mapping = parse_mapping(request.form.get("mapping_json", "{}"))
                except json.JSONDecodeError:
                    flash("Unable to parse the coordinate mapping.", "danger")
                    return redirect(url_for("certificates"))

                common_details = {
                    "event_name": request.form.get("event_name", "").strip(),
                    "event_body": request.form.get("event_body", "").strip(),
                    "signature_name": request.form.get("signature_name", "").strip(),
                    "date": request.form.get("certificate_date", "").strip(),
                }
                prefix = request.form.get("certificate_prefix", "001").strip() or "001"
                date_code = request.form.get("certificate_date_code", datetime.utcnow().strftime("%d%m%Y"))

                attendees = load_attendees(data_file_path)
                if not attendees:
                    flash("The uploaded file does not contain any attendees.", "danger")
                    return redirect(url_for("certificates"))

                if intent == "generate_preview":
                    preview_filename = f"preview_{uuid.uuid4().hex}.png"
                    preview_path = preview_dir / preview_filename
                    generate_preview(
                        template_path,
                        mapping,
                        attendees[0],
                        common_details,
                        font_path,
                        preview_path,
                    )
                    update_certificate_context(preview_image=f"uploads/previews/{preview_filename}")
                    flash("Preview generated successfully.", "success")
                    return redirect(url_for("certificates"))

                if intent == "generate_certificates":
                    job_id = uuid.uuid4().hex
                    job_output_dir = generated_dir / job_id
                    generated_files = generate_certificates(
                        template_path,
                        attendees,
                        mapping,
                        common_details,
                        font_path,
                        job_output_dir,
                        prefix,
                        date_code,
                    )
                    zip_path = generated_dir / f"merito_certificates_{job_id}.zip"
                    bundle_certificates(generated_files, zip_path)

                    db.certificate_jobs.insert_one(
                        {
                            "job_id": job_id,
                            "count": len(generated_files),
                            "template": template_filename,
                            "font": font_name,
                            "created_by": current_user().get("name"),
                            "created_at": datetime.utcnow(),
                            "zip_path": f"uploads/generated/merito_certificates_{job_id}.zip",
                        }
                    )
                    clear_certificate_context()
                    return send_file(
                        zip_path,
                        as_attachment=True,
                        download_name=f"merito-certificates-{date_code}.zip",
                        mimetype="application/zip",
                    )

        preview_image = None
        if context.get("preview_image"):
            preview_image = url_for("static", filename=context["preview_image"])

        return render_template(
            "certificates/generator.html",
            data_preview=data_preview,
            attendee_count=attendee_count,
            data_filename=context.get("data_filename"),
            templates=templates,
            fonts=fonts,
            preview_image=preview_image,
            mapper_fields=CERTIFICATE_FIELDS,
        )

    @app.route("/certificates/winners", methods=["GET", "POST"])
    @login_required
    @admin_required
    def winner_certificates():
        template_dir: Path = app.config["TEMPLATE_UPLOAD_FOLDER"]
        generated_dir: Path = app.config["CERTIFICATE_OUTPUT_FOLDER"]

        templates = ensure_default_templates(template_dir)
        fonts = list_fonts(app.config["FONT_FOLDER"], app.config["DEFAULT_FONTS"])

        if request.method == "POST":
            winners_json = request.form.get("winners_json", "[]")
            try:
                winners = json.loads(winners_json)
            except json.JSONDecodeError:
                flash("Unable to read winner details.", "danger")
                return redirect(url_for("winner_certificates"))

            if not winners:
                flash("Add at least one winner.", "danger")
                return redirect(url_for("winner_certificates"))

            template_filename = request.form.get("template_filename")
            font_name = request.form.get("font_name")

            try:
                template_path = resolve_template_path(app, template_filename)
                font_path = resolve_font_path(app, font_name)
            except FileNotFoundError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("winner_certificates"))

            try:
                mapping = parse_mapping(request.form.get("mapping_json", "{}"))
            except json.JSONDecodeError:
                flash("Unable to parse the coordinate mapping.", "danger")
                return redirect(url_for("winner_certificates"))

            common_details = {
                "event_name": request.form.get("event_name", "").strip(),
                "event_body": request.form.get("event_body", "").strip(),
                "signature_name": request.form.get("signature_name", "").strip(),
                "date": request.form.get("certificate_date", "").strip(),
            }
            prefix = request.form.get("certificate_prefix", "WIN")
            date_code = request.form.get("certificate_date_code", datetime.utcnow().strftime("%d%m%Y"))

            job_id = uuid.uuid4().hex
            output_dir = generated_dir / f"winners_{job_id}"
            generated_files = generate_certificates(
                template_path,
                winners,
                mapping,
                common_details,
                font_path,
                output_dir,
                prefix,
                date_code,
            )
            zip_path = generated_dir / f"winner_certificates_{job_id}.zip"
            bundle_certificates(generated_files, zip_path)

            get_db().certificate_jobs.insert_one(
                {
                    "job_id": job_id,
                    "count": len(generated_files),
                    "template": template_filename,
                    "font": font_name,
                    "mode": "winner",
                    "created_by": current_user().get("name"),
                    "created_at": datetime.utcnow(),
                    "zip_path": f"uploads/generated/winner_certificates_{job_id}.zip",
                }
            )

            return send_file(
                zip_path,
                as_attachment=True,
                download_name=f"winner-certificates-{date_code}.zip",
                mimetype="application/zip",
            )

        return render_template(
            "certificates/winners.html",
            templates=templates,
            fonts=fonts,
            mapper_fields=WINNER_FIELDS,
        )


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)


