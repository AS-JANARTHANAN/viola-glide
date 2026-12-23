"""Offline fixtures. No live calls, project credentials or personal files."""
import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import zipfile

import file_memory as fm
import file_service as service


class Document:
    def __init__(self, name=""):
        self.id = name
        self.data = {}
        self.items = {}

    def collection(self, name):
        return self.items.setdefault(name, Document(name))

    document = collection

    def get(self):
        return self

    def to_dict(self):
        return self.data.copy()

    def set(self, value, merge=True):
        self.data.update(value)

    update = set

    def delete(self):
        self.data.clear()

    def stream(self):
        return self.items.values()

    def list_documents(self):
        return self.items.values()


class FileSuite(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        self.idx=fm.Index(self.folder/"memory.db")
        self.addCleanup(self.idx.close)
        self.user=Document()
        env = patch.dict(os.environ, VIOLA_PUSH_TOPIC="test", VIOLA_MEMORY_DIR=temp.name, VIOLA_MEMORY_VISION_MODEL="")
        env.start()
        self.addCleanup(env.stop)
        modules = patch.dict(sys.modules, {"firebase_admin": NS(firestore=NS(DELETE_FIELD=None, ArrayUnion=lambda x: x))})
        modules.start()
        self.addCleanup(modules.stop)
        fake=patch.object(service,"user",lambda:self.user)
        fake.start()
        self.addCleanup(fake.stop)

    def test_search_after_expiry_and_forget(self):
        msg=service.ref("messages","m1")
        msg.set({"image":base64.b64encode(b"sample").decode()})
        conv=service.ref("conversations","test")
        interaction=conv.collection("interactions").document("r1")
        interaction.set({"text":"Read attachment."})
        with patch.object(fm,"ocr",return_value="TNEB electricity bill Rs 1,840 due 24 Dec. Account 123456789012"):
            service.enqueue("m1",msg.data,"r1","test","Read bill","Due Dec 24")
            with service.index() as idx:
                service.drain(idx)
                sha=msg.data["file_id"]
                self.assertEqual(interaction.data["files"][0]["media_id"],sha)
                self.assertIn("1840",conv.data["file_terms"])
                self.assertIn("TNEB",msg.data["file_title"])
                service.control(idx,sha,"keep")
                service.expire(idx,1e11)
                self.assertTrue(msg.data["image"])
                service.control(idx,sha,"unpin")
                service.expire(idx,1e11)
                self.assertFalse(msg.data["image"])
                self.assertIn("1,840",service.recall_file("electricity"))
                self.assertIn("1,840",service.recall_file("மின்சாரம்"))
                self.assertIn("1,840",service.recall_file("minsaram bill evlo"))
                self.assertNotIn("123456789012",service.recall_file("TNEB"))
                service.control(idx,sha,"forget")
                self.assertFalse(idx.find("TNEB"))
                self.assertFalse(msg.data["file_title"])
                self.assertFalse(conv.data["file_terms"])
                self.assertFalse(interaction.data["files"])
                self.assertFalse(service.ref("file_cards",sha).data)

    def test_duplicate_event_and_new_result(self):
        with patch.object(fm,"ocr",return_value="receipt") as ocr:
            for i in ("first","again","again"):
                card,seen=self.idx.remember(b"B","image/png","pic.png","phone",i,result=i)
            self.assertTrue(seen)
            self.assertEqual(ocr.call_count,1)
            self.assertEqual(card["result"],"again")
            self.assertEqual(self.idx.db.execute("select count(*) from uses").fetchone()[0],2)
            self.assertEqual(len(self.idx.find("receipt")),1)

    def test_task_completion(self):
        row={"image":base64.b64encode(b"abc").decode()}
        service.ref("messages","m2").set(row)
        with patch.object(fm,"ocr",return_value="project brief"):
            # Separate the events even on Windows clocks with coarse resolution.
            with patch.object(service, "time", NS(time=lambda: 1_700_000_000)):
                service.enqueue("m2",row,"answer")
            service.finish_task("run",{"reply_id":"answer","title":"Draft"},"done","Invoice prepared","")
            with service.index() as idx:
                service.drain(idx)
                self.assertIn("Invoice prepared",idx.find("invoice")[0]["result"])

    def test_failed_cloud_write_protects_raw_and_retries(self):
        row={"image":base64.b64encode(b"img").decode()}
        service.ref("messages","m3").set(row)
        service.enqueue("m3",row)
        with service.index() as idx,patch.object(fm,"ocr",return_value="test"):
            with patch.object(Document,"set",side_effect=IOError("offline")):
                service.drain(idx)
            self.assertEqual(idx.db.execute("SELECT failures FROM queue").fetchone()[0],1)
            service.expire(idx,1e11)
            self.assertTrue(service.ref("messages","m3").data["image"])
        with service.index() as idx:
            service.drain(idx,now=1e11)
            self.assertEqual(idx.db.execute("SELECT count(*) FROM queue").fetchone()[0],0)
            self.assertTrue(service.ref("messages","m3").data["file_id"])

    def test_pdf_page_22(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        buf = io.BytesIO()
        pdf = PdfWriter()
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        for number in range(1, 31):
            page = pdf.add_blank_page(width=612, height=792)
            page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
            text = "internship deadline April" if number == 22 else "ordinary content " * 50
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 10 700 Td ({text}) Tj ET".encode())
            page.replace_contents(stream)
        pdf.write(buf)
        card,_=self.idx.remember(buf.getvalue(),"application/pdf","training.pdf","phone","a")
        self.assertLess(len(json.dumps(card,ensure_ascii=False).encode()),20000)
        self.assertIn("Page 22",self.idx.find("internship")[0]["match"])

    def test_slides(self):
        out=io.BytesIO()
        with zipfile.ZipFile(out,"w") as z:
            for i,t in [(2,"Acme update"),(1,"Welcome")]:
                z.writestr(f"ppt/slides/slide{i}.xml",f'<a:t xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">{t}</a:t>')
        self.idx.remember(out.getvalue(),"application/vnd.openxmlformats-officedocument.presentationml.presentation","pitch.pptx","phone","b")
        self.assertIn("Slide 2",self.idx.find("Acme")[0]["match"])

    def test_transcript_and_redaction(self):
        self.idx.remember(b"clip","video/mp4","vlog.mp4","phone","v",transcript="Football match\nOTP: 883152\npassword ABC\nPIN 1777\n1234 1234 1234")
        result=json.dumps(self.idx.find("football"))
        self.assertIn("Football",result)
        for secret in ("883152","ABC","1777","1234 1234"):
            self.assertNotIn(secret,result)

    def test_phone_attachment_and_expiry(self):
        doc = service.ref("media", "file1")
        data = b"abcdefghijk"
        doc.set({"size": len(data), "where": "firestore", "mime": "text/plain", "name": "note.txt"})
        chunks = doc.collection("chunks")
        for i in sorted(range(len(data)), key=str):
            chunks.document(str(i)).set({"data": data[i:i+1]})
        msg = service.ref("messages", "m5")
        msg.set({"media_id": "file1"})
        service.enqueue("m5", msg.data)
        with service.index() as idx:
            service.drain(idx)
            sha = fm.signature(data)
            self.assertEqual(msg.data["file_id"], sha)
            self.assertIn("abcdefghijk", service.recall_file("note"))
            doc.update({"file_id": "different"})
            service.expire(idx, 1e11)
            self.assertEqual(service.load_attachment("file1")[0], data)
            doc.update({"file_id": sha})
            service.expire(idx, 1e11)
            self.assertTrue(doc.data["raw_deleted"])
            self.assertTrue(all(not chunk.data for chunk in chunks.stream()))
            self.assertTrue(msg.data["file_expired"])
            self.assertIn("abcdefghijk", service.recall_file("note"))
            service.control(idx, sha, "forget")
            self.assertFalse(doc.data)

    def test_reject_incomplete_or_oversized_upload(self):
        doc = service.ref("media", "file2")
        doc.set({"where": "firestore", "mime": "text/plain"})
        doc.collection("chunks").document("1").set({"data": b"abc"})
        for size in (2, 3, 4, fm.MAX_BYTES + 1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                doc.update({"size": size})
                service.load_attachment("file2")

    def test_pdf_laptop_read_with_task(self):
        with patch.object(service, "time", NS(time=lambda: 1_700_000_000)):
            service.remember_read("exam.pdf","Group four results","study")
        service.finish_task("study",{"title":"Check the document"},"done","Revision complete","")
        with service.index() as idx:
            service.drain(idx)
            self.assertEqual(idx.find("exam")[0]["result"],"done Revision complete")
            self.assertIn("excerpt",idx.db.execute("SELECT action FROM uses ORDER BY at LIMIT 1").fetchone()[0])

    def test_card_without_readback_protects_copy(self):
        row={"image":base64.b64encode(b"readback").decode()}
        service.ref("messages","m4").set(row)
        service.enqueue("m4",row)
        with service.index() as idx,patch.object(fm,"ocr",return_value="test"):
            service.drain(idx)
            sha=idx.find("test")[0]["sha256"]
            service.ref("file_cards",sha).delete()
            service.expire(idx,1e11)
            self.assertTrue(service.ref("messages","m4").data["image"])

    def test_account_isolation(self):
        with service.index() as i:
            i.remember(b"personal","text/plain","memo","desktop","1")
        with patch.dict(os.environ,VIOLA_PUSH_TOPIC="other"),service.index() as j:
            self.assertFalse(j.find("personal"))


if __name__ == "__main__":
    unittest.main()
