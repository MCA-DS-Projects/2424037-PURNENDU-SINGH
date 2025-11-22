# Merito – Event & Certificate Management

Merito is a full-stack Flask application for managing academic events, collecting registrations, and generating personalised certificates (including winner awards) from spreadsheet data. It is designed so coordinators can handle everything from a single dashboard while students see a curated view of the published event.

## Key Features

- **Role-based authentication** with admin enrolment via a special key.
- **Event publishing** with QR code generation for the registration link.
- **Bulk certificate generator** that:
  - Accepts Excel/CSV attendee lists.
  - Lets admins pick from default or custom templates.
  - Provides drag-to-map coordinates for each dynamic field.
  - Supports multiple fonts bundled with the app.
  - Produces PNG certificates and a downloadable ZIP archive.
- **Winner certificate flow** for bespoke trophies / podium placements.
- **MongoDB persistence** for users, events, and certificate job history.

## Project Structure

```
Merito_final/
├── app.py
├── config.py
├── requirements.txt
├── services/
│   └── db.py
├── static/
│   ├── css/main.css
│   ├── js/{coords.js, preview.js}
│   └── uploads/ (excels, templates, previews, generated zips, qr codes)
├── templates/
│   ├── base.html
│   ├── auth/, dashboard/, events/, certificates/
│   └── (legacy static templates retained for reference)
└── utils/
    ├── cert_gen.py
    ├── qrcode_utils.py
    └── zip_utils.py
```

## Getting Started

1. **Install dependencies**
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Create a `.env` file** (same folder as `config.py`):
   ```
   SECRET_KEY=replace-me
   MONGO_URI=mongodb://localhost:27017/merito
   ADMIN_SPECIAL_KEY=MERITO-ADMIN-2025
   CERTIFICATE_NUMBER_PREFIX=001
   ```

3. **Run MongoDB** locally (Atlas or Docker also works).

4. **Start the development server**
   ```bash
   flask --app app.py --debug run
   ```
   Visit http://127.0.0.1:5000 to access Merito.

## Usage Notes

- Register with the admin special key to gain elevated privileges; every other sign-up becomes a student role automatically.
- Default certificate templates and fonts are generated on first run under `static/uploads/templates` and `static/fonts`.
- Generated previews and ZIP archives live in `static/uploads/previews` and `static/uploads/generated` respectively.
- The certificate generator expects at least the columns `Name`, `Course`, and `Email` (case-insensitive). Additional columns become available as fields for coordinate mapping automatically.

## Extending Merito

- Configure different certificate numbering schemes by editing `utils/cert_gen.py`.
- Add more fonts by dropping `.ttf` files in `static/fonts` and listing them in `Config.DEFAULT_FONTS`.
- Hook additional analytics widgets into `templates/dashboard/admin.html` using the `certificate_jobs` collection.

## License

This project is provided as-is for educational purposes. Adapt and extend it for your institution’s needs.


