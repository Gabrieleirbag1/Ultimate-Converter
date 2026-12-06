from flask import Flask, render_template, request, redirect, url_for, flash, send_file, Response, jsonify
from flask_uploads import UploadSet, UploadNotAllowed, configure_uploads, ALL
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime, timedelta
from uuid import uuid4
from db import db
import os

from utils import ALLOWED_EXTENSIONS, FORMATS
from converter import ManageConversion
from models import Media, DownloadToken
from logs import log
from exception import DbError
from web import WebDownloader
from progress import UserError, start_job, get_job, warn

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///data.db'
app.config['UPLOADED_FILES_DEST'] = os.path.join(app.root_path, 'uploads')
app.config['OUTPUT_FILES_DEST'] = os.path.join(app.root_path, 'output')
app.config['MAX_CONTENT_LENGTH'] = 1 * 1024 * 1024 * 1024  # 1GB
app.config['MAX_OUTPUT_FOLDER_SIZE'] = 20 * 1024 * 1024 * 1024  # 20 GB
app.secret_key = os.urandom(24) 

db.init_app(app)

files = UploadSet('files', ALL)
configure_uploads(app, files)

def get_format_category(extension: str) -> str | None:
    """This function returns the category of the format based on the extension.
    
    :param str extension: The extension of the file.
    
    :return: The category of the format.
    :rtype: str | None"""
    for category, extensions in FORMATS.items():
        if extension in extensions:
            return category
    return None

def get_full_extension(filename: str) -> str | None:
    """This function returns the full extension of the file.
    
    :param str filename: The name of the file.
    
    :return: The full extension of the file.
    :rtype: str | None"""
    lower_name = filename.lower()
    # Longest extensions first so 'm2ts' wins over 'ts' and 'tar.gz' over 'gz'
    for ext in sorted(ALLOWED_EXTENSIONS, key=len, reverse=True):
        if lower_name.endswith(f".{ext}"):
            return ext
    return None

def get_folder_size(folder: str) -> int:
    """This function returns the total size of the folder.
    
    :param str folder: The path to the folder.
    
    :return: The total size of the folder.
    :rtype: int"""
    total_size = 0
    for dirpath, dirnames, filenames in os.walk(folder):
        for f in filenames:
            fp = os.path.join(dirpath, f)
            total_size += os.path.getsize(fp)
    return total_size

def check_size(file_size: int) -> bool:
    """This function checks if the total size of the output folder exceeds the maximum allowed size.
    
    :param int file_size: The size of the file to be added to the output folder.
    
    :return: True if the total size of the output folder does not exceed the maximum allowed size, False otherwise.
    :rtype: bool"""
    output_folder_size = get_folder_size(app.config['OUTPUT_FILES_DEST'])
    max_size = app.config['MAX_OUTPUT_FOLDER_SIZE']
    if output_folder_size + file_size > max_size:
        return False
    return True

def start_scheduler():
    """This function starts the scheduler to remove expired files."""
    scheduler = BackgroundScheduler()
    if not scheduler.running:
        scheduler.add_job(func=auto_remove_output_file, trigger="interval", minutes=5)
        scheduler.start()

def sanitize_filename(filename):
    """Sanitize filename to ensure it can be safely stored in the database.
    
    :param str filename: The filename to sanitize.
    :return: A sanitized filename suitable for database storage.
    :rtype: str
    """
    # Replace any surrogate pairs with replacement character
    try:
        # Test if it can be properly encoded
        filename.encode('utf-8')
        return filename
    except UnicodeEncodeError:
        # Replace problematic characters
        return ''.join(c if ord(c) < 0xD800 or ord(c) > 0xDFFF else '_' for c in filename)

def create_media(filename: str, filetype: str, filepath: str):
    """This function creates a new media entry in the database.
    
    :param str filename: The name of the file.
    :param str filetype: The type of the file.
    :param str filepath: The path to the file."""
    # Sanitize the filename before database operations
    safe_filename = sanitize_filename(filename)
    log(f'Creating media: {safe_filename}', "INFO")
    
    existing_media = Media.query.filter_by(filename=safe_filename).first()
    if existing_media:
        log(f'Media with filename {safe_filename} already exists. Updating existing entry.', "INFO")
        existing_media.filetype = filetype
        existing_media.filepath = filepath
        existing_media.filesize = os.path.getsize(filepath)
    else:
        media = Media(filename=safe_filename, filetype=filetype, filepath=filepath, filesize=os.path.getsize(filepath))
        db.session.add(media)
    db.session.commit()

def create_token(output_file: str) -> str:
    """This function creates a download token for the output file.
    
    :param str output_file: The path to the output file.
    
    :return: The download token.
    :rtype: str"""
    token = str(uuid4())
    expires_at = datetime.now() + timedelta(hours=1)
    
    filename = os.path.basename(output_file)
    safe_filename = sanitize_filename(filename)
    
    media = Media.query.filter_by(filename=safe_filename).first()

    if not media:
        log(f"Media {safe_filename} was not found in db.", level="CRITICAL")
        raise DbError(f"Media {safe_filename} was not found in db.")

    download_token = DownloadToken(token=token, filename=media.filename, expires_at=expires_at)
    db.session.add(download_token)
    db.session.commit()
    return token

def remove_uploaded_file(filepath: str):
    """This function removes the uploaded file.

    :param str filepath: The path to the uploaded file."""
    if os.path.exists(filepath):
        os.remove(filepath)

def auto_remove_output_file():
    """This function removes expired files from the output folder."""
    # Run twice when debug mode is on
    with app.app_context():
        expired_tokens = DownloadToken.query.filter(DownloadToken.expires_at < datetime.now()).all()
        for token in expired_tokens:
            file_path = os.path.join(app.config['OUTPUT_FILES_DEST'], token.filename)
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except IsADirectoryError:
                    log(f"Error removing file: {file_path}", "ERROR")
            media = Media.query.filter_by(filename=token.filename).first()
            if media:
                db.session.delete(media)
            db.session.delete(token)
        log(f"Removed {len(expired_tokens)} expired files.", "INFO")        
        db.session.commit()

@app.route('/')
def home() -> Response:
    """This function renders the home page.
    
    :return: The home page.
    :rtype: Response"""
    return render_template('index.html')

@app.route('/download_page/<token>/')
def download_page(token: str) -> Response:
    """This function renders the download page.
    
    :param str token: The download token.
    
    :return: The download page.
    :rtype: Response
    """
    download_token = DownloadToken.query.filter_by(token=token).first()
    if download_token and download_token.expires_at > datetime.now():
        media = Media.query.filter_by(filename=download_token.filename).first()
        if media:
            file_size_mb = round(media.filesize / (1024 * 1024), 2)
            format = get_format_category(media.filetype.split(' (autotrace)')[0])
            log(f" format: {format}, {media.filetype}, {media.filetype.split(' (autotrace)')[0]}", "DEBUG")
            return render_template('download.html', token=download_token.token, filename=media.filename, filesize=file_size_mb, filetype=media.filetype, format=format)
    flash('The download link has expired or is invalid.', "error")
    return redirect(url_for('home'))

@app.route('/download/<token>/')
def download(token: str) -> Response:
    """This function downloads the file.
    
    :param str token: The download token.
    
    :return: The file to download.
    :rtype: Response"""
    download_token = DownloadToken.query.filter_by(token=token).first()
    if download_token and download_token.expires_at > datetime.now():
        media = Media.query.filter_by(filename=download_token.filename).first()
        if media and os.path.isfile(media.filepath):
            return send_file(media.filepath, as_attachment=True)
        if media:
            log(f"File {media.filepath} referenced by token {token} is missing on disk.", "ERROR")
    flash('The download link has expired or is invalid.', "error")
    return redirect(url_for('home'))

def wants_progress() -> bool:
    """True when the form was posted by the progress bar script (see progress.js):
    the work then runs in the background and the browser polls its progress."""
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'

def run_in_background(task, *args) -> Response:
    """Run a task in a background job, inside an application context

    :return: The id of the job, polled on /progress/<job_id>/
    :rtype: Response"""
    def task_in_app_context():
        with app.app_context():
            return task(*args)

    job = start_job(task_in_app_context)
    return jsonify(job_id=job.id), 202

def form_error(message: str, endpoint: str) -> Response:
    """Report an error to the user, as JSON for the progress bar script or as a flash message"""
    if wants_progress():
        return jsonify(error=message), 400
    flash(message, "error")
    return redirect(url_for(endpoint))

def save_upload(file) -> tuple[str, str]:
    """Check and save an uploaded file

    :return: The name of the saved file and its extension
    :rtype: tuple[str, str]
    :raises UserError: If the file is too big or not allowed"""
    file_size = len(file.read())
    file.seek(0)  # Reset file pointer to the beginning

    if not check_size(file_size):
        raise UserError('The total size of the output folder exceeds the maximum allowed size.')

    filetype = get_full_extension(file.filename)
    try:
        if filetype in ALLOWED_EXTENSIONS:
            return files.save(file), filetype
        raise UploadNotAllowed
    except UploadNotAllowed:
        raise UserError('File type not allowed.')

def run_conversion(filename: str, output_format: str, filetype: str) -> str:
    """Convert an uploaded file and register the result

    :return: The download token of the converted file
    :rtype: str
    :raises UserError: If the conversion failed"""
    conversion = ManageConversion(filename, output_format, filetype)
    try:
        if conversion.converter.convert():
            create_media(conversion.converter.output_file_name, os.path.basename(output_format), conversion.converter.output_file)
            return create_token(conversion.converter.output_file)
        raise UserError('An error occurred during the conversion. Please try again.')
    finally:
        remove_uploaded_file(conversion.converter.input_file)

def run_web_download(url: str, filetype: str, resolution: str, codec: str) -> str:
    """Download a media from the web and register it

    :return: The download token of the downloaded file
    :rtype: str
    :raises UserError: If the download failed"""
    web = WebDownloader(url, filetype, resolution=resolution, codec=codec)
    if not web.setup_download():
        raise UserError('An error occurred during the download. Please try again.')

    original_filename = os.path.basename(web.filename)
    safe_filename = sanitize_filename(original_filename)

    if safe_filename != original_filename:
        original_path = web.filename
        new_path = os.path.join(os.path.dirname(original_path), safe_filename)
        try:
            os.rename(original_path, new_path)
            filepath = new_path
            log(f"Renamed file: {original_filename} → {safe_filename}", "INFO")
        except OSError as e:
            log(f"Error renaming file: {str(e)}", "ERROR")
            remove_uploaded_file(original_path)
            raise UserError('An error occurred while saving the downloaded file. Please try again.')
    else:
        filepath = web.filename

    try:
        file_size = os.path.getsize(filepath)
    except FileNotFoundError:
        log(f"File not found: {filepath}, cannot get its size", "ERROR")
        raise UserError('The file could not be downloaded. Please check the URL and try again.')

    if not check_size(file_size):
        os.remove(filepath)
        raise UserError('The total size of the output folder exceeds the maximum allowed size.')

    create_media(safe_filename, os.path.basename(filetype), filepath)
    for message in web.warnings:
        # In a background job, the warnings are flashed by the progress route
        if not warn(message):
            flash(message, "warning")
    return create_token(filepath)

@app.route('/convert/', methods=['GET', 'POST'])
def convert() -> Response:
    """This function converts the uploaded file to the desired format.

    Posted by the progress bar script, the conversion runs in the background and
    the id of its job is returned; otherwise the conversion is done before answering.
    
    :return: The convert page, the download page or the id of the conversion job.
    :rtype: Response"""
    if request.method == 'POST' and 'file' in request.files:
        output_format = request.form['file-format']
        try:
            filename, filetype = save_upload(request.files['file'])
        except UserError as e:
            return form_error(str(e), 'convert')

        log(filetype, "DEBUG")
        log(output_format, "DEBUG")

        if wants_progress():
            return run_in_background(run_conversion, filename, output_format, filetype)
        try:
            token = run_conversion(filename, output_format, filetype)
        except UserError as e:
            return form_error(str(e), 'convert')
        return redirect(url_for('download_page', token=token))
    return render_template('convert.html')

@app.route('/web/', methods=['GET', 'POST'])
def web() -> Response:
    """This function downloads the file from the web.

    Posted by the progress bar script, the download runs in the background and
    the id of its job is returned; otherwise the download is done before answering.
    
    :return: The web page, the download page or the id of the download job.
    :rtype: Response"""
    log(f'Getting form {request.form}', "DEBUG")
    if request.method == 'POST' and 'url' in request.form:
        url = request.form['url']
        filetype = request.form['file-format']
        resolution = request.form.get('resolution', 'best')
        codec = request.form.get('codec', 'best')
        log(f"File format web {filetype}", "DEBUG")

        if wants_progress():
            return run_in_background(run_web_download, url, filetype, resolution, codec)
        try:
            token = run_web_download(url, filetype, resolution, codec)
        except UserError as e:
            return form_error(str(e), 'web')
        return redirect(url_for('download_page', token=token))
    return render_template('web.html')

@app.route('/progress/<job_id>/')
def progress(job_id: str) -> Response:
    """This function returns the progress of a conversion or download job.

    :param str job_id: The id of the job.

    :return: The state of the job, with the download page URL once it is done.
    :rtype: Response"""
    job = get_job(job_id)
    if job is None:
        return jsonify(error='Unknown or expired task.'), 404
    state = job.to_dict()
    if job.status == 'done':
        # Shown by the download page the browser is redirected to
        for message in job.pop_warnings():
            flash(message, "warning")
        state['redirect'] = url_for('download_page', token=job.result)
    return jsonify(state)

def main():
    """This function initializes the database and starts the scheduler."""
    with app.app_context():
        db.create_all()
    start_scheduler()

if __name__ == '__main__':
    main()
    # 8084 is used by the production container: the development server defaults to 8085
    app.run(port=int(os.environ.get('PORT', 8085)), debug=True)