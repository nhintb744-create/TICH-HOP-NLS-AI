import os
import uuid
from flask import Flask, request, render_template, send_file, flash, redirect, url_for

from pipeline import integrate_docx

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "outputs")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "doi-secret-key-nay-khi-deploy")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20MB

AVAILABLE_KHOI = ["6", "7", "8", "9"]


@app.route("/", methods=["GET"])
def home():
    return render_template("home.html")


@app.route("/tich-hop", methods=["GET"])
def tich_hop():
    return render_template("tich_hop.html", khoi_list=AVAILABLE_KHOI)


@app.route("/cham-diem", methods=["GET"])
def cham_diem():
    return render_template("cham_diem.html")


@app.route("/process", methods=["POST"])
def process():
    khoi = request.form.get("khoi")
    file = request.files.get("giao_an")
    include_hskt = request.form.get("include_hskt") == "on"
    disability_type = request.form.get("disability_type", "both")
    if disability_type not in ("both", "tri_tue", "van_dong"):
        disability_type = "both"

    if khoi not in AVAILABLE_KHOI:
        flash("Khối không hợp lệ.")
        return redirect(url_for("tich_hop"))
    if not file or not file.filename.lower().endswith(".docx"):
        flash("Vui lòng chọn file .docx hợp lệ.")
        return redirect(url_for("tich_hop"))

    job_id = uuid.uuid4().hex[:12]
    input_path = os.path.join(UPLOAD_DIR, f"{job_id}_input.docx")
    output_name = f"{os.path.splitext(file.filename)[0]}_da_tich_hop_NLS_AI.docx"
    output_path = os.path.join(OUTPUT_DIR, f"{job_id}_{output_name}")

    file.save(input_path)

    try:
        log = integrate_docx(input_path, output_path, khoi, include_hskt=include_hskt,
                              disability_type=disability_type)
    except Exception as e:
        flash(f"Có lỗi khi xử lý file: {e}")
        return redirect(url_for("tich_hop"))
    finally:
        if os.path.exists(input_path):
            os.remove(input_path)

    return render_template("result.html", log=log, download_id=os.path.basename(output_path),
                            output_name=output_name)


@app.route("/download/<path:fname>", methods=["GET"])
def download(fname):
    # fname is the stored filename (job_id + output_name); serve it and clean up after
    path = os.path.join(OUTPUT_DIR, fname)
    if not os.path.exists(path):
        flash("File không còn tồn tại — vui lòng xử lý lại.")
        return redirect(url_for("tich_hop"))
    # tách lại tên hiển thị đẹp (bỏ job_id ở đầu)
    display_name = fname.split("_", 1)[1] if "_" in fname else fname
    return send_file(path, as_attachment=True, download_name=display_name)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
