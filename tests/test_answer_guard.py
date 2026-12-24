from contextlib import closing
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
from openpyxl import Workbook

from fixtures import synthetic_package
from knowledge import publish
from pipeline import create_job, run
from storage import Store


class AnswerGuard(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.source = self.store.root / "reports.csv"
        with closing(self.store.connect()) as db:
            self.package = publish(db, synthetic_package(), "test")

    def test_forbidden_mapping(self):
        for name in ("gold_label", "Other", "No Abnormalities", "醫師標註", "ＧＲＯＵＮＤ truth"):
            for key, body in [(name, "report"), ("id", name)]:
                with self.assertRaisesRegex(ValueError, "ANSWER_COLUMN_MAPPING"):
                    self.store.import_data(self.source, key, body)
        with self.assertRaisesRegex(ValueError, "HOLDOUT_REPORT_COLUMN_REQUIRED"):
            self.store.import_data(self.source, "id", "custom", role="holdout")
        self.source.write_text("id,alpha\n1,POSITIVE\n")
        data = self.store.import_data(self.source, "id", "alpha")
        with self.assertRaisesRegex(ValueError, "ANSWER_COLUMN_MAPPING"):
            create_job(self.store, data["dataset_id"], self.package, "rule-only")

    def test_ambiguous_headers(self):
        self.source.write_text("id,report,REPORT\n1,text,secret\n")
        with self.assertRaisesRegex(ValueError, "AMBIGUOUS_INPUT_COLUMNS"):
            self.store.import_data(self.source, "id", "report")

    def test_only_report_reaches_model(self):
        text = "Findings: No interval change in alpha."
        record = {"id": "key", "report": text, "alpha": "hidden", "Other": "secret",
                  "gold_label": "restricted"}
        self.source.write_text(",".join(record) + "\n" + ",".join(record.values()) + "\n")
        book = Workbook()
        book.active.append(list(record))
        book.active.append(list(record.values()))
        book.save(self.source.with_suffix(".xlsx"))
        pq.write_table(pa.Table.from_pylist([record]), self.source.with_suffix(".parquet"))
        for suffix in (".csv", ".xlsx", ".parquet"):
            data = self.store.import_data(self.source.with_suffix(suffix), "id", "report")
            stored = pq.read_table(self.store.checked_path(data["shards"][0])).to_pylist()
            self.assertEqual(set(stored[0]), {"source_key", "report_id", "text", "content_hash"})
            job = create_job(self.store, data["dataset_id"], self.package, "full", {"adapter": "fixed"})
            with patch("pipeline.request", return_value=[dict(finding_id="alpha", label="NOT_MENTIONED")]) as send:
                run(self.store, job)
                send.assert_called_once()
                self.assertEqual(send.call_args.args[1], text)
                for secret in ("hidden", "secret", "restricted"):
                    self.assertNotIn(secret, str(send.call_args))
