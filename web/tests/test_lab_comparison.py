"""Private experiment aggregation, template import and a real isolated demo session."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

from services import lab_comparison as compare


class ExperimentComparisonTests(unittest.TestCase):
    def test_stats_repeats_sample_sd_and_bad_cell(self):
        exp = SimpleNamespace(name="Тест")
        source = dict(exp=exp, label="A")
        rows, _, _ = compare._stats([
            (source, {"x": [compare.Decimal(x) for x in ("9.8", "10", "10.2")]}),
            (source, {"x": [compare.Decimal("11")]})], "x")
        self.assertEqual((3, "10,00", "0,20"), (rows[0]["n"], rows[0]["mean"], rows[0]["sd"]))
        self.assertEqual(("—", "1,00"), (rows[1]["sd"], rows[1]["delta"]))
        with self.assertRaisesRegex(ValueError, "строка 3"):
            compare._stats([(source, {"x": [1, None, 2]})], "x")

    def test_csv_and_invalid_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "input.csv")
            item = dict(exp=SimpleNamespace(id="one"), file=object())
            with patch.object(compare, "_lj", SimpleNamespace(_experiment_file_disk_path=lambda *_: path),
                              create=True):
                path.write_text("ID;X\nA;9,80\nB;10,2\n", encoding="utf-8-sig")
                columns = compare._read(item)
                self.assertEqual([compare.Decimal("9.80"), compare.Decimal("10.2")], columns["X"])
                path.write_text("X,X\n1,2\n")
                with self.assertRaisesRegex(ValueError, "разные названия"):
                    compare._read(item)

    def test_invalid_template(self):
        with self.assertRaises(ValueError):
            compare._docx_text(b"invalid")
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("word/document.xml", b"<!DOCTYPE x><x/>")
        with self.assertRaises(ValueError):
            compare._docx_text(stream.getvalue())

    def test_private_demo_sources_and_exports(self):
        # App setup binds SQLite and file storage to the working directory on import.
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, BASE_PATH="/demo", LABJOURNAL_DEMO="1",
                       NOTEBOOKS_PATH=str(Path(tmp, "notebooks")), EXPERIMENT_FILES_DIR=str(Path(tmp, "files")),
                       TG_BOT_TOKEN="", PYTHONPATH=os.pathsep.join([str(Path(__file__).resolve().parents[1]),
                                                                   os.environ.get("PYTHONPATH", "")]))
            run = subprocess.run([sys.executable, "-c", _DEMO_SMOKE], cwd=tmp, env=env,
                                 capture_output=True, timeout=60, text=True)
            self.assertEqual(0, run.returncode, run.stderr[-2500:])


_DEMO_SMOKE = """
from fastapi.testclient import TestClient
from bs4 import BeautifulSoup
import app,io
from docx import Document
a,b = [TestClient(app.app,base_url="https://testserver") for _ in range(2)]
for client in a,b:
    assert client.get("/demo/dashboard").status_code == 200
url="/demo/lab-comparison"
page = a.get(url)
assert page.status_code == 200 and "0,20" in page.text
inputs = BeautifulSoup(page.content, "html.parser").select("#lc-sources input[name=source]")
assert len(inputs) == 3
assert b.get(url, params={"source": inputs[0]["value"]}).status_code == 404
reagent = BeautifulSoup(page.content, "html.parser").select("select[name=reagent] option")[1]["value"]
assert b.get(url,params={"reagent":reagent,"format":"csv"}).status_code == 404
csv=a.get(url,params={"format":"csv"})
assert "10,00" in csv.text and "ЛабСнаб" in csv.text
doc=Document()
doc.add_paragraph("Сводная форма {{results}}")
doc.add_paragraph("{{materials}}")
buf=io.BytesIO()
doc.save(buf)
upload=a.post(url+"/template",files={"file":("custom.docx",buf.getvalue())})
assert upload.status_code==200
template=upload.url.params["template"]
assert b.get(url,params={"format":"docx","template":template}).status_code == 404
report=a.get(url, params={"format":"docx","template":template,"reagent":reagent})
d=Document(io.BytesIO(report.content))
assert d.tables[0].cell(1,2).text == "10,00" and d.tables[0].cell(1,3).text == "0,20"
assert "ЛабСнаб" in d.tables[1].cell(1,2).text
assert any("Сводная форма" in p.text for p in d.paragraphs)
assert any("Дополнительно из справочника" in p.text for p in d.paragraphs)
with app.SessionLocal() as db:
    assert db.get(app.ReagentDB, reagent).amount == "100"
"""
