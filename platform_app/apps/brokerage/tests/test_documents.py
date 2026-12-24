"""Deal room documents: upload checks, storage outside the web root, download access and headers
(spec ab1-brokerage-prototype, decision 8 and acceptance criterion 7)."""
import hashlib
import io
import os
import re
import zipfile
from types import SimpleNamespace

import pytest

from platform_app.apps.brokerage import constants, uploads
from platform_app.apps.brokerage.models.room import Document, Message
from platform_app.core.extensions import db
from platform_app.core.models.alert import Notification

PDF = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 17
JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00" + b"\x00" * 8 + b"\xff\xd9"
EXE = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 56
GOOD_NAME = "0123456789abcdef0123456789abcdef.pdf"


def _docx(with_body=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml" if with_body else "word/styles.xml", "<w:document/>")
    return buf.getvalue()


DOCX = _docx()


@pytest.fixture()
def upload_dir(app, tmp_path, monkeypatch):
    monkeypatch.delenv("BROKERAGE_UPLOAD_DIR", raising=False)
    folder = tmp_path / "uploads"           # missing on purpose: save() creates it
    app.config["BROKERAGE_UPLOAD_DIR"] = str(folder)
    return folder


@pytest.fixture()
def uploads_off(app, monkeypatch):
    monkeypatch.delenv("BROKERAGE_UPLOAD_DIR", raising=False)
    app.config["BROKERAGE_UPLOAD_DIR"] = None


@pytest.fixture()
def deal(brk):
    seller = brk.member("seller", name="Sally Docseller", company="Paper Power LLC")
    buyer = brk.member("buyer", name="Bruno Docbuyer", company="Ledger Load Co")
    broker = brk.member("broker", name="Bea Docbroker")
    listing = brk.listing(seller)
    room = brk.room(listing, buyer, broker=broker, revealed=True)
    return SimpleNamespace(seller=seller, buyer=buyer, broker=broker, listing=listing, room=room)


def _html(r):
    return r.get_data(as_text=True)


def _upload(client, room, data, name, **kw):
    return client.post(f"/brokerage/rooms/{room.id}/documents", data={"file": (io.BytesIO(data), name)},
                       content_type="multipart/form-data", **kw)


def _docs(room=None):
    stmt = db.select(Document).order_by(Document.id)
    if room is not None:
        stmt = stmt.filter_by(room_id=room.id)
    return db.session.execute(stmt).scalars().all()


def _files(folder):
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


def _notes(member):
    return db.session.execute(db.select(Notification).filter_by(user_id=member.user_id)).scalars().all()


def _last_message(room):
    return db.session.execute(
        db.select(Message).filter_by(room_id=room.id).order_by(Message.id.desc()).limit(1)).scalar()


def _store(room, uploader, folder, data=PDF, name=GOOD_NAME, filename="Signed.pdf"):
    """A Document row and its file, made directly (for download tests)."""
    os.makedirs(folder, exist_ok=True)
    (folder / name).write_bytes(data)
    doc = Document(workspace_id=room.workspace_id, room_id=room.id, uploader_id=uploader.id, filename=filename,
                   stored_name=name, content_type="application/pdf", size_bytes=len(data),
                   sha256=hashlib.sha256(data).hexdigest())
    db.session.add(doc)
    db.session.commit()
    return doc


# --- uploads ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("name, data, ctype, filename", [
    ("Term sheet.pdf", PDF, "application/pdf", "Term_sheet.pdf"),
    ("site-map.png", PNG, "image/png", "site-map.png"),
    ("meter.jpg", JPG, "image/jpeg", "meter.jpg"),
    ("meter photo.JPEG", JPG, "image/jpeg", "meter_photo.JPEG"),
    ("Draft PPA.docx", DOCX, constants.UPLOAD_TYPES["docx"], "Draft_PPA.docx"),
])
def test_each_allowed_type_is_stored(client, brk, deal, upload_dir, name, data, ctype, filename):
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, data, name)
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/brokerage/rooms/{deal.room.id}#docs")
    [doc] = _docs(deal.room)
    assert doc.filename == filename and doc.content_type == ctype and doc.size_bytes == len(data)
    assert doc.sha256 == hashlib.sha256(data).hexdigest() and doc.uploader_id == deal.buyer.id
    assert doc.workspace_id == deal.room.workspace_id
    assert re.fullmatch(r"[0-9a-f]{32}\.(pdf|png|jpg|jpeg|docx)", doc.stored_name)
    assert doc.stored_name.endswith("." + name.rsplit(".", 1)[1].lower())
    assert _files(upload_dir) == [doc.stored_name] and (upload_dir / doc.stored_name).read_bytes() == data
    if os.name == "posix":
        assert (upload_dir / doc.stored_name).stat().st_mode & 0o777 == 0o600
        assert upload_dir.stat().st_mode & 0o777 == 0o700
    msg = _last_message(deal.room)
    assert msg.kind == "system" and msg.body == f"Buyer {deal.buyer.handle} shared {filename}."
    assert len(_notes(deal.seller)) == 1 and len(_notes(deal.broker)) == 1 and _notes(deal.buyer) == []
    assert _notes(deal.seller)[0].url == f"/brokerage/rooms/{deal.room.id}"


@pytest.mark.parametrize("name", ["setup.exe", "notes.txt", "contract", "contract.pdf.exe", "page.html", "a.zip",
                                  "image.gif", "macro.docm"])
def test_wrong_extension_refused(client, brk, deal, upload_dir, name):
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, PDF, name, follow_redirects=True)
    assert "That kind of file cannot be shared" in _html(r)
    assert _docs() == [] and _files(upload_dir) == []


@pytest.mark.parametrize("name, data", [("contract.pdf", EXE), ("photo.png", PDF), ("photo.jpg", PNG),
                                        ("scan.jpeg", b"\xff\xd8 not quite"), ("terms.pdf", b"PDF-1.4 no percent")])
def test_content_must_match_the_extension(client, brk, deal, upload_dir, name, data):
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, data, name, follow_redirects=True)
    assert "is not really a ." in _html(r)
    assert _docs() == [] and _files(upload_dir) == []


@pytest.mark.parametrize("data", [_docx(with_body=False), b"PK\x03\x04" + b"not a zip at all" * 4, PDF])
def test_docx_must_be_a_word_zip(client, brk, deal, upload_dir, data):
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, data, "agreement.docx", follow_redirects=True)
    assert "That Word file could not be read" in _html(r)
    assert _docs() == [] and _files(upload_dir) == []


def test_empty_file_refused(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, b"", "empty.pdf", follow_redirects=True)
    assert "That file is empty." in _html(r) and _docs() == []


def test_missing_file_refused(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    r = client.post(f"/brokerage/rooms/{deal.room.id}/documents", data={}, follow_redirects=True)
    assert "Pick a file to share" in _html(r) and _docs() == []


def test_size_limit(client, brk, deal, upload_dir, monkeypatch):
    monkeypatch.setattr(constants, "UPLOAD_MAX_BYTES", 64)
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, PDF.ljust(65, b" "), "big.pdf", follow_redirects=True)
    assert "That file is too big. The limit is 64 bytes." in _html(r) and _docs() == []
    _upload(client, deal.room, PDF.ljust(64, b" "), "just-right.pdf")
    [doc] = _docs()
    assert doc.size_bytes == 64


def test_request_far_over_the_limit_is_413(client, brk, deal, upload_dir, monkeypatch):
    monkeypatch.setattr(constants, "UPLOAD_MAX_BYTES", 1000)
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, PDF + b" " * (70 * 1024), "huge.pdf")
    assert r.status_code == 413 and _docs() == [] and _files(upload_dir) == []


def test_uploads_switched_off(client, brk, deal, uploads_off):
    brk.login(client, deal.buyer)
    html = _html(client.get(f"/brokerage/rooms/{deal.room.id}"))
    assert "Document sharing is switched off on this server." in html and 'type="file"' not in html
    r = _upload(client, deal.room, PDF, "terms.pdf")
    assert r.status_code == 302 and r.headers["Location"].endswith("#docs")
    assert "Document sharing is switched off on this server." in _html(client.get(r.headers["Location"]))
    assert _docs() == []


def test_upload_hint_names_everyone_who_can_open_a_file(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    html = _html(client.get(f"/brokerage/rooms/{deal.room.id}"))
    assert "The buyer, the seller, the buyer's broker and desk managers can open it." in html
    assert "Only the people in this room" not in html
    no_broker = brk.room(brk.listing(deal.seller), deal.buyer, revealed=True)
    html = _html(client.get(f"/brokerage/rooms/{no_broker.id}"))
    assert "The buyer, the seller and desk managers can open it." in html


def test_unwritable_upload_folder_is_a_clear_error(client, brk, deal, app, tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_bytes(b"")
    app.config["BROKERAGE_UPLOAD_DIR"] = str(blocker)
    brk.login(client, deal.buyer)
    r = _upload(client, deal.room, PDF, "terms.pdf", follow_redirects=True)
    assert "The file could not be saved." in _html(r) and _docs() == []


def test_failed_database_write_removes_the_file(client, brk, deal, upload_dir, monkeypatch):
    from platform_app.apps.brokerage.views import rooms as rooms_view

    def boom(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(rooms_view, "_notify_others", boom)
    brk.login(client, deal.buyer)
    assert _upload(client, deal.room, PDF, "terms.pdf").status_code == 500
    assert _docs() == [] and _files(upload_dir) == []


def test_save_refuses_when_uploads_are_off(app, brk, deal, uploads_off):
    from werkzeug.datastructures import FileStorage
    with pytest.raises(ValueError, match="switched off"):
        uploads.save(deal.room, deal.buyer, FileStorage(io.BytesIO(PDF), filename="terms.pdf"))


def test_upload_dir_from_the_environment(app, monkeypatch, tmp_path):
    app.config["BROKERAGE_UPLOAD_DIR"] = None
    monkeypatch.setenv("BROKERAGE_UPLOAD_DIR", str(tmp_path))
    assert uploads.upload_dir() == str(tmp_path)
    monkeypatch.setenv("BROKERAGE_UPLOAD_DIR", "   ")
    assert uploads.upload_dir() is None
    app.config["BROKERAGE_UPLOAD_DIR"] = str(tmp_path / "cfg")
    assert uploads.upload_dir() == str(tmp_path / "cfg")


def test_upload_before_the_reveal_is_403(client, brk, upload_dir):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    room = brk.room(brk.listing(seller), buyer)
    for who in (buyer, seller, brk.manager()):
        brk.login(client, who)
        assert _upload(client, room, PDF, "early.pdf").status_code == 403
        brk.logout(client)
    assert _docs() == [] and _files(upload_dir) == []


@pytest.mark.parametrize("role", ["buyer", "seller", "broker"])
def test_stranger_upload_is_404(client, brk, deal, upload_dir, role):
    brk.login(client, brk.member(role))
    assert _upload(client, deal.room, PDF, "x.pdf").status_code == 404
    assert _docs() == [] and _files(upload_dir) == []


def test_manager_can_share_a_document(client, brk, deal, upload_dir):
    brk.login(client, brk.manager(name="Mia Manager"))
    assert _upload(client, deal.room, PDF, "Brokerage terms.pdf").status_code == 302
    [doc] = _docs()
    assert _last_message(deal.room).body == "The brokerage shared Brokerage_terms.pdf."
    for party in (deal.seller, deal.buyer, deal.broker):
        assert len(_notes(party)) == 1
    brk.logout(client)
    brk.login(client, deal.seller)
    html = _html(client.get(f"/brokerage/rooms/{deal.room.id}"))
    assert "Brokerage_terms.pdf" in html and "The brokerage" in html and "Mia Manager" not in html
    assert doc.uploader_id != deal.seller.id


@pytest.mark.parametrize("raw, want", [
    ("../../etc/evil name.pdf", ("etc_evil_name.pdf", "pdf")),
    ("\u5408\u540c.pdf", ("document.pdf", "pdf")),
    (".pdf", ("document.pdf", "pdf")),
    ("r\u00e9sum\u00e9.docx", ("resume.docx", "docx")),
    ("x" * 300 + ".pdf", ("x" * 156 + ".pdf", "pdf")),
    ("PLAN.PNG", ("PLAN.PNG", "png")),
    ("setup.exe", ("", "exe")),
    ("", ("", "")),
])
def test_filenames_are_cleaned(app, raw, want):
    assert uploads._name_and_ext(raw) == want


def test_path_tricks_in_the_upload_name_stay_in_the_folder(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    _upload(client, deal.room, PDF, "../../outside.pdf")
    [doc] = _docs()
    assert doc.filename == "outside.pdf" and _files(upload_dir) == [doc.stored_name]
    assert not (upload_dir.parent / "outside.pdf").exists()


def test_room_page_lists_documents(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    html = _html(client.get(f"/brokerage/rooms/{deal.room.id}"))
    assert 'enctype="multipart/form-data"' in html and 'accept=".pdf,.png,.jpg,.jpeg,.docx"' in html
    assert "No documents yet." in html and "up to 10 MB" in html
    _upload(client, deal.room, PDF, "Term sheet.pdf")
    [doc] = _docs()
    html = _html(client.get(f"/brokerage/rooms/{deal.room.id}"))
    assert f'href="/brokerage/documents/{doc.id}"' in html and "Term_sheet.pdf" in html and "1 KB" in html
    brk.logout(client)
    brk.login(client, deal.seller)
    html = _html(client.get(f"/brokerage/rooms/{deal.room.id}"))
    assert "Term_sheet.pdf" in html and deal.buyer.display_name in html


# --- downloads ------------------------------------------------------------------------------------------
def test_download_headers_for_every_party_and_managers(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    _upload(client, deal.room, PDF, "Term sheet.pdf")
    [doc] = _docs()
    brk.logout(client)
    for who in (deal.buyer, deal.seller, deal.broker, brk.manager()):
        brk.login(client, who)
        r = client.get(f"/brokerage/documents/{doc.id}")
        assert r.status_code == 200 and r.data == PDF
        assert r.headers["Content-Type"] == "application/pdf"
        assert r.headers["Content-Disposition"].startswith("attachment") and "Term_sheet.pdf" in \
            r.headers["Content-Disposition"]
        assert r.headers["Cache-Control"] == "private, no-store"
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        r.close()
        brk.logout(client)


def test_download_content_type_follows_the_stored_type(client, brk, deal, upload_dir):
    brk.login(client, deal.buyer)
    _upload(client, deal.room, DOCX, "Draft.docx")
    [doc] = _docs()
    r = client.get(f"/brokerage/documents/{doc.id}")
    assert r.headers["Content-Type"] == constants.UPLOAD_TYPES["docx"] and r.data == DOCX
    r.close()


@pytest.mark.parametrize("role", ["buyer", "seller", "broker"])
def test_download_is_404_for_strangers(client, brk, deal, upload_dir, role):
    doc = _store(deal.room, deal.buyer, upload_dir)
    brk.login(client, brk.member(role))
    assert client.get(f"/brokerage/documents/{doc.id}").status_code == 404
    assert client.get("/brokerage/documents/999999").status_code == 404


def test_download_needs_sign_in(client, brk, deal, upload_dir):
    doc = _store(deal.room, deal.buyer, upload_dir)
    r = client.get(f"/brokerage/documents/{doc.id}")
    assert r.status_code == 302 and "/brokerage/login" in r.headers["Location"]


def test_download_before_the_reveal_is_for_managers_only(client, brk, upload_dir):
    seller, buyer = brk.member("seller"), brk.member("buyer")
    room = brk.room(brk.listing(seller), buyer)
    doc = _store(room, seller, upload_dir)
    brk.login(client, buyer)
    assert client.get(f"/brokerage/documents/{doc.id}").status_code == 403
    brk.logout(client)
    brk.login(client, brk.manager())
    r = client.get(f"/brokerage/documents/{doc.id}")
    assert r.status_code == 200 and r.data == PDF
    r.close()


def test_download_of_a_missing_file_is_404(client, brk, deal, upload_dir):
    doc = _store(deal.room, deal.buyer, upload_dir)
    os.remove(upload_dir / doc.stored_name)
    brk.login(client, deal.buyer)
    assert client.get(f"/brokerage/documents/{doc.id}").status_code == 404


def test_download_with_uploads_switched_off_is_404(client, brk, deal, upload_dir, app):
    doc = _store(deal.room, deal.buyer, upload_dir)
    app.config["BROKERAGE_UPLOAD_DIR"] = None
    brk.login(client, deal.buyer)
    assert client.get(f"/brokerage/documents/{doc.id}").status_code == 404


@pytest.mark.parametrize("stored", [
    "../secret.pdf", "..\\secret.pdf", "/etc/passwd", "C:\\secret.pdf", "abc.pdf", "",
    "0123456789abcdef0123456789abcdef.exe", "0123456789ABCDEF0123456789ABCDEF.pdf",
    "0123456789abcdef0123456789abcdef.PDF", "0123456789abcdef0123456789abcdef.pdf\n",
    "0123456789abcdef0123456789abcdef.pdf/../../x.pdf", "0123456789abcdef0123456789abcde.pdf",
    "../0123456789abcdef0123456789abcdef.pdf", "0123456789abcdef0123456789abcdef.pdf.exe", None,
])
def test_path_for_refuses_tampered_names(app, upload_dir, stored):
    with pytest.raises(ValueError):
        uploads.path_for(Document(stored_name=stored))


def test_path_for_accepts_its_own_names(app, upload_dir):
    path = uploads.path_for(Document(stored_name=GOOD_NAME))
    assert os.path.dirname(path) == os.path.abspath(str(upload_dir)) and os.path.basename(path) == GOOD_NAME


def test_tampered_row_cannot_be_downloaded(client, brk, deal, upload_dir, tmp_path):
    (tmp_path / "secret.pdf").write_bytes(PDF)
    doc = _store(deal.room, deal.buyer, upload_dir)
    doc.stored_name = "../secret.pdf"
    db.session.commit()
    brk.login(client, deal.buyer)
    assert client.get(f"/brokerage/documents/{doc.id}").status_code == 404


def test_discard_removes_only_stored_files(app, upload_dir, tmp_path):
    os.makedirs(upload_dir)
    (upload_dir / GOOD_NAME).write_bytes(PDF)
    (tmp_path / "keep.pdf").write_bytes(PDF)
    uploads.discard("../keep.pdf")
    uploads.discard(GOOD_NAME)
    assert _files(upload_dir) == [] and (tmp_path / "keep.pdf").exists()
