"""Classifier groundwork. Run: python -m unittest test_classifier (from backend/).

The training and serving tests are offline: SPECTER2 is replaced by small synthetic vectors, so they check the
machinery (data loading, training, promotion, serving), not how good a real model would be. The label-capture
tests run the app's real scope stage, like test_api: they need the local database (docker compose up -d) and use
SPECTER2 if it is cached (set HF_HUB_OFFLINE=1 to avoid network access).
"""
import contextlib
import csv
import io
import json
import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import numpy as np

import testenv  # noqa: F401  (must come before app)
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, classifier, config, embeddings, main, pipeline, seed, taxonomy
from app.db import Session
from app.models import CorrectionLabel, ManuscriptFile
from training import check_labels, dataset, features, make_practice_data, promote, train
from training import export as training_export

BACKEND = Path(__file__).parent
NAMES = taxonomy.subdomains()
DIM = 32


def fake_embed(texts, batch=8):
    """A direction per subdomain named in the text, plus fixed noise: learnable, offline, deterministic."""
    out = []
    for text in texts:
        vec = np.random.RandomState(abs(hash_text(text)) % (2 ** 31)).randn(DIM) * 0.15
        for j, name in enumerate(NAMES):
            if name in text:
                vec[j] += 1.0
        out.append(vec / np.linalg.norm(vec))
    return np.array(out, dtype=np.float32)


def hash_text(text):  # stable across runs, unlike hash()
    return sum((i + 1) * ord(c) for i, c in enumerate(text))


def write_csv(path, per_label=24, drop=None, extra=()):
    rows = []
    for j, name in enumerate(NAMES):
        if name == drop:
            continue
        for i in range(per_label):
            second = NAMES[(j + 1) % len(NAMES)] if i % 6 == 0 else None
            title = f"{name} study {i}" + (f" and {second}" if second else "")
            labels = f"{name}; {second}" if second else name
            rows.append({"title": title, "abstract": f"A paper on {name}, variant {i}.", "subdomains": labels,
                         "year": 2015 + (i % 9), "source": ""})
    rows += list(extra)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["title", "abstract", "subdomains", "year", "source"])
        w.writeheader()
        w.writerows(rows)
    return path


class Base(unittest.TestCase):
    fake_embeddings = True

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="arview-clf-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        patches = [mock.patch.object(features, "CACHE", self.tmp / "cache"),
                   mock.patch.object(config, "CLASSIFIER_DIR", self.tmp / "models")]
        if self.fake_embeddings:  # the database tests run the real scope stage, which needs real-sized vectors
            patches.append(mock.patch.object(embeddings, "embed", fake_embed))
        for target in patches:
            target.start()
            self.addCleanup(target.stop)
        classifier.reset()
        self.addCleanup(classifier.reset)

    def trained(self, version="v1", **kw):
        csv_path = write_csv(self.tmp / "labels.csv", **kw)
        return train.train(csv_path, self.tmp / "models", seed=0, target=0.8, curve=False, version=version,
                           log=lambda *_: None)


class Taxonomy(Base):
    def test_every_topic_in_the_shipped_list_has_a_seed_reviewer(self):
        from app import seed
        shipped = taxonomy.subdomains(Path(__file__).parent / "app" / "taxonomy.json")
        covered = {d for _, _, _, _, domains, _, _ in seed.REVIEWERS for d in domains}
        self.assertEqual([t for t in shipped if t not in covered], [],
                         "reviewer matching needs reviewer domains that use the taxonomy's names")

    def test_loads_and_rejects_duplicates(self):
        self.assertEqual(len(NAMES), 5)
        bad = self.tmp / "t.json"
        bad.write_text(json.dumps({"version": 1, "subdomains": ["A", "A"]}))
        with self.assertRaises(ValueError):
            taxonomy.load(bad)


class Dataset(Base):
    def test_cleans_and_reports(self):
        path = self.tmp / "d.csv"
        path.write_text(
            "title,abstract,subdomains\n"
            "One,Abstract one,strategy | entrepreneurship\n"        # case and separator tolerated
            "Two,Abstract two,Astrology\n"                          # unknown subdomain
            "one,Abstract again,Strategy\n"                         # same title as row 1
            "Four,,Strategy\n"                                      # blank abstract
            "Five,Abstract five,\n")                                # no label
        data = dataset.load(path)
        self.assertEqual([r["labels"] for r in data.rows], [["Strategy", "Entrepreneurship"]])
        self.assertEqual(sorted(p["kind"] for p in data.problems),
                         ["blank", "duplicate", "no_label", "unknown_label"])
        errors, _ = dataset.floor_report(data)
        self.assertEqual(len(errors), 5)  # every subdomain is under the floor

    def test_cells_may_hold_line_breaks(self):
        # Spreadsheet exports often keep line breaks (and odd separators such as U+2028) inside a quoted abstract.
        path = self.tmp / "d.csv"
        path.write_text('title,abstract,subdomains\n'
                        '"One","Line one\nline two\r\nline\u2028three, with a comma",Strategy\n'
                        '"Two","Plain",Entrepreneurship\n', encoding="utf-8", newline="")
        data = dataset.load(path)
        self.assertEqual(data.problems, [])
        self.assertEqual([(r["title"], r["labels"]) for r in data.rows],
                         [("One", ["Strategy"]), ("Two", ["Entrepreneurship"])])
        self.assertEqual(data.rows[0]["abstract"], "Line one line two line three, with a comma")

    def test_quotes_commas_and_semicolon_files(self):
        abstract = 'It\'s the firm\'s "strategy", we argue; managers\' views differ, don\'t they?'  # quotes, commas
        for delimiter in (",", ";"):
            path = self.tmp / "d.csv"
            q = lambda s: '"' + s.replace('"', '""') + '"'  # noqa: E731
            path.write_text(delimiter.join(["title", "abstract", "subdomains"]) + "\n"
                            + delimiter.join([q("One"), q(abstract), q("Strategy")]) + "\n", encoding="utf-8")
            data = dataset.load(path)
            self.assertEqual(data.problems, [], delimiter)
            self.assertEqual((data.rows[0]["abstract"], data.rows[0]["labels"]), (abstract, ["Strategy"]), delimiter)

    def test_checker_refuses_what_the_trainer_would_refuse(self):
        path = self.tmp / "small.csv"
        every = "; ".join(NAMES)
        path.write_text("title,abstract,subdomains\n" + "".join(f"T{i},Abstract {i},{every}\n" for i in range(10)))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(check_labels.main([str(path)]), 1)  # every subdomain has 10, but 10 papers cannot be tested
        self.assertIn("too few to hold out a test set", out.getvalue())
        with self.assertRaisesRegex(dataset.DatasetError, "too few to hold out"):
            train.train(path, self.tmp / "models", 0, 0.8, False, "x", log=lambda *_: None)

    def test_kappa_is_defined_when_only_one_expert_is_constant(self):
        path = self.tmp / "k.csv"
        rows = ["title,abstract,subdomains,subdomains2"]
        for i in range(10):  # expert 1 says Strategy every time; expert 2 only for half
            rows.append(f"T{i},Abstract {i},Strategy,{'Strategy' if i < 5 else 'Entrepreneurship'}")
        path.write_text("\n".join(rows))
        kappa = {n: k for n, _, k in check_labels.agreement(dataset.load(path))}
        self.assertEqual(kappa["Strategy"], 0.0)
        self.assertIsNone(kappa["Human Resource Management"])  # both experts never used it: 0/0

    def test_missing_column_is_refused(self):
        path = self.tmp / "d.csv"
        path.write_text("title,abstract\nOne,Two\n")
        with self.assertRaisesRegex(dataset.DatasetError, "subdomains"):
            dataset.load(path)

    def test_checker_reports_agreement(self):
        path = self.tmp / "d.csv"
        rows = ["title,abstract,subdomains,subdomains2"]
        for i in range(8):
            rows.append(f"T{i},Abstract {i},{'Strategy' if i % 2 else 'Entrepreneurship'},"
                        f"{'Strategy' if i % 2 or i == 0 else 'Entrepreneurship'}")
        path.write_text("\n".join(rows))
        kappa = {n: k for n, _, k in check_labels.agreement(dataset.load(path))}
        self.assertIsNotNone(kappa["Strategy"])
        self.assertIsNone(kappa["Human Resource Management"])  # never used: undefined


class Training(Base):
    def test_trains_writes_a_version_and_beats_the_baseline(self):
        folder = self.trained()
        self.assertEqual({p.name for p in folder.iterdir()}, {"model.joblib", "metrics.json", "taxonomy.json"})
        m = json.loads((folder / "metrics.json").read_text())
        self.assertGreater(m["macro_f1"], m["baseline_always_most_common"]["macro_f1"] + 0.3)
        self.assertEqual(set(m["per_subdomain"]), set(NAMES))
        self.assertEqual(m["test_split"], "newest papers by year")
        self.assertEqual(len(m["data_sha256"]), 64)
        # Nothing goes live by itself.
        self.assertFalse((self.tmp / "models" / "CURRENT").exists())

    def test_baseline_label_comes_from_training_papers_not_the_test_set(self):
        art = __import__("joblib").load(self.trained() / "model.joblib")
        X = fake_embed([f"{n} study" for n in NAMES for _ in range(6)])
        Y = np.zeros((len(X), len(NAMES)), dtype=int)
        Y[:, 1] = 1  # in these "test" papers the most common subdomain is the second one
        result = train.evaluate(art, X, Y, majority=0)  # but in the training papers it was the first
        self.assertEqual(result["baseline_always_most_common"]["subdomain"], NAMES[0])

    def test_features_cache_survives_a_half_written_entry(self):
        rows = [{"title": "Strategy study", "abstract": "About Strategy."}]
        first = features.embed_rows(rows)
        (entry,) = (self.tmp / "cache").glob("*.npy")
        entry.write_bytes(entry.read_bytes()[:20])  # a run stopped mid-write
        np.testing.assert_allclose(features.embed_rows(rows), first)
        self.assertEqual(list((self.tmp / "cache").glob("*.tmp")), [])

    def test_practice_download_refuses_more_than_one_page(self):
        with self.assertRaises(SystemExit):
            make_practice_data.main(["--per-topic", "40"])  # Entrepreneurship would ask for 120
        with self.assertRaises(ValueError):
            make_practice_data.fetch("T1", 101, 1, self.tmp)

    def test_versions_are_never_overwritten(self):
        self.trained("v1")
        with self.assertRaises(FileExistsError):
            self.trained("v1")

    def test_refuses_too_few_examples_and_unknown_labels(self):
        with self.assertRaisesRegex(dataset.DatasetError, "Not enough examples"):
            self.trained(per_label=6)
        with self.assertRaisesRegex(dataset.DatasetError, "Not enough examples"):
            self.trained(drop="Strategy")
        bad = {"title": "X", "abstract": "Y", "subdomains": "Astrology", "year": 2020, "source": ""}
        with self.assertRaisesRegex(dataset.DatasetError, "not in the subdomain list"):
            self.trained(extra=[bad])

    def test_warns_when_labels_are_automatic(self):
        extra = [{"title": f"Auto {i}", "abstract": "x", "subdomains": "Strategy", "year": 2020,
                  "source": "openalex"} for i in range(2)]
        folder = self.trained(extra=extra)
        self.assertEqual(json.loads((folder / "metrics.json").read_text())["automatic_labels"], ["openalex"])

    def test_learning_curve(self):
        path = write_csv(self.tmp / "labels.csv")
        folder = train.train(path, self.tmp / "models", 0, 0.8, True, "curve", log=lambda *_: None)
        curve = json.loads((folder / "metrics.json").read_text())["learning_curve"]
        self.assertEqual([c["fraction"] for c in curve], [0.25, 0.5, 0.75, 1.0])
        self.assertLess(curve[0]["train_papers"], curve[-1]["train_papers"])


class Serving(Base):
    def test_no_model_until_promoted(self):
        self.trained()
        with self.assertRaises(classifier.Unavailable):
            classifier.predict("Strategy study", "x")  # trained, but a person has not promoted it
        promote.promote("v1", self.tmp / "models")
        result = classifier.predict("A Strategy study", "A paper on Strategy.")
        self.assertIn("Strategy", result["labels"])
        self.assertEqual(result["version"], "v1")
        self.assertEqual(set(result["per_model"]), {"logreg", "mlp", "boosting"})
        self.assertEqual(set(result["scores"]), set(NAMES))
        self.assertIsInstance(result["consensus"], bool)

    def test_a_model_for_another_subdomain_list_is_not_used(self):
        self.trained()
        promote.promote("v1", self.tmp / "models")
        classifier.predict("A Strategy study", "A paper on Strategy.")  # fine while the lists match
        with mock.patch.object(taxonomy, "subdomains", return_value=["Marketing", "Finance"]):
            with self.assertRaises(classifier.Unavailable):
                classifier.predict("A Strategy study", "A paper on Strategy.")
            s = {"title": "T", "abstract": "A", "keywords": [], "runs": [], "audit": [], "labels": None}
            self.assertTrue(pipeline.run_classification(s))  # the stand-in runs, and cannot name these areas
            self.assertEqual((s["labels"]["subdomains"], s["labels"]["needsManual"]), ([], True))

    def test_a_corrupt_model_falls_back_instead_of_blocking_papers(self):
        (self.tmp / "models" / "bad").mkdir(parents=True)
        (self.tmp / "models" / "bad" / "model.joblib").write_bytes(b"truncated, not a model")
        (self.tmp / "models" / "CURRENT").write_text("bad\n")
        with self.assertRaises(classifier.Unavailable):
            classifier.predict("T", "A")
        s = {"title": "A plain study", "abstract": "A", "keywords": [], "runs": [], "audit": [], "labels": None}
        pipeline.run_classification(s)  # no exception: the keyword stage runs
        self.assertEqual(s["runs"][0]["modelVersion"], pipeline.MODEL)

    def test_a_model_missing_a_part_is_unavailable(self):
        (self.tmp / "models" / "odd").mkdir(parents=True)
        __import__("joblib").dump({"version": "odd"}, self.tmp / "models" / "odd" / "model.joblib")
        (self.tmp / "models" / "CURRENT").write_text("odd\n")
        with self.assertRaises(classifier.Unavailable):
            classifier.load()

    def test_a_bad_promotion_leaves_the_live_model_alone(self):
        self.trained("good")
        self.trained("broken")
        promote.promote("good", self.tmp / "models")
        (self.tmp / "models" / "broken" / "metrics.json").write_text('{"macro_f1": 0.')  # truncated
        with self.assertRaisesRegex(ValueError, "unreadable"):
            promote.promote("broken", self.tmp / "models")
        self.assertEqual(classifier.current_version(self.tmp / "models"), "good")

    def test_promote_rejects_paths_and_clear_turns_it_off(self):
        self.trained()
        for bad in ("../x", "", "nope"):
            with self.assertRaises((ValueError, FileNotFoundError), msg=bad):
                promote.promote(bad, self.tmp / "models")
        promote.promote("v1", self.tmp / "models")
        self.assertTrue(promote.clear(self.tmp / "models"))
        with self.assertRaises(classifier.Unavailable):
            classifier.load()

    def test_stage_is_always_for_the_editor_unless_auto_accept(self):
        sub = lambda: {"title": "T", "abstract": "A", "keywords": ["k"], "runs": [], "audit": [], "labels": None}  # noqa: E731
        canned = {"version": "v9", "labels": ["Strategy"], "confidence": 0.95, "consensus": True,
                  "scores": {"Strategy": 0.95}, "per_model": {"logreg": ["Strategy"], "mlp": ["Strategy"],
                                                               "boosting": ["Strategy"]}}
        with mock.patch.object(classifier, "predict", return_value=canned):
            s = sub()
            self.assertTrue(pipeline.run_classification(s))  # consensus, still flagged: suggest only
            self.assertEqual((s["labels"]["subdomains"], s["runs"][0]["modelVersion"]), (["Strategy"], "v9"))
            with mock.patch.object(config, "CLASSIFIER_AUTO_ACCEPT", True):
                self.assertFalse(pipeline.run_classification(sub()))
                disagree = dict(canned, consensus=False)
                with mock.patch.object(classifier, "predict", return_value=disagree):
                    self.assertTrue(pipeline.run_classification(sub()))  # no consensus: always flagged

    def test_an_unsure_model_fills_in_no_label(self):
        sub = lambda: {"title": "T", "abstract": "A", "keywords": ["k"], "runs": [], "audit": [], "labels": None}  # noqa: E731
        unsure = {"version": "v9", "labels": ["Strategy"], "confidence": 0.31, "consensus": False,
                  "scores": {"Strategy": 0.31}, "per_model": {"logreg": ["Strategy"], "mlp": ["Entrepreneurship"],
                                                               "boosting": ["Strategy"]}}
        for auto in (False, True):
            with mock.patch.object(classifier, "predict", return_value=unsure), \
                    mock.patch.object(config, "CLASSIFIER_AUTO_ACCEPT", auto):
                s = sub()
                self.assertTrue(pipeline.run_classification(s))  # always for the editor, auto-accept or not
                self.assertEqual(s["labels"], {"subdomains": [], "suggested": ["Strategy"], "needsManual": True,
                                               "keywords": ["k"]})
                self.assertIn("by hand", s["runs"][0]["summary"])

    def test_the_mock_on_a_changed_subdomain_list_only_hints(self):
        s = {"title": "A plain study of strategy", "abstract": "A", "keywords": [], "runs": [], "audit": [],
             "labels": None}
        with mock.patch.object(taxonomy, "subdomains", return_value=["Strategy", "Marketing"]):
            self.assertTrue(pipeline.run_classification(s))  # always for the editor, auto-accept or not
            with mock.patch.object(config, "CLASSIFIER_AUTO_ACCEPT", True):
                self.assertTrue(pipeline.run_classification({**s, "runs": [], "audit": []}))
        self.assertEqual(s["labels"], {"subdomains": [], "suggested": ["Strategy"], "needsManual": True, "keywords": []})
        self.assertIn("by hand", s["runs"][0]["summary"])

    def test_without_a_model_the_mock_runs_unchanged(self):
        s = {"title": "An interdisciplinary study", "abstract": "A", "keywords": [], "runs": [], "audit": [],
             "labels": None}
        self.assertTrue(pipeline.run_classification(s))
        self.assertEqual(s["runs"][0]["modelVersion"], pipeline.MODEL)
        self.assertFalse(pipeline.run_classification({**s, "title": "A plain study", "runs": [], "audit": []}))


class LabelCapture(Base):
    fake_embeddings = False

    def setUp(self):
        super().setUp()
        seed.reset()
        self.c = TestClient(main.app)
        res = self.c.post("/api/auth/login", json={"email": "admin@demo.org", "password": auth.PASSWORD})
        self.c.headers.update({"Authorization": f"Bearer {res.json()['token']}"})

    def rows(self):
        with Session() as session:
            return list(session.scalars(select(CorrectionLabel).order_by(CorrectionLabel.id)))

    def decide(self, **body):
        return self.c.post("/api/submissions/s2/stages/classification/decision", json=body)

    def test_accepting_unchanged_is_recorded(self):
        suggested = self.c.get("/api/submissions/s2").json()["labels"]["subdomains"]
        self.assertEqual(self.decide(action="approve").status_code, 200)
        (row,) = self.rows()
        self.assertEqual((row.field, row.ai_value, row.human_value), ("subdomains", suggested, suggested))
        self.assertEqual(row.model_version, pipeline.MODEL)

    def test_a_correction_after_a_rerun_is_recorded_and_exported(self):
        self.assertEqual(self.decide(action="rerun", reason="check again").status_code, 200)
        self.assertEqual(self.rows(), [])  # a re-run is not a decision
        suggested = self.c.get("/api/submissions/s2").json()["labels"]["subdomains"]
        self.assertEqual(self.decide(action="approve", subdomains=["Strategy", "Entrepreneurship"]).status_code, 200)
        (row,) = self.rows()
        self.assertEqual((row.ai_value, row.human_value), (suggested, ["Strategy", "Entrepreneurship"]))

        with Session() as session:
            self.assertEqual(training_export.summary(session)["per_subdomain"], {"Strategy": 1, "Entrepreneurship": 1})
            rate = training_export.summary(session)["unchanged_by_model"][pipeline.MODEL]
            self.assertEqual((rate["decisions"], rate["unchanged"]), (1, 0))
            out = self.tmp / "labels.jsonl"
            self.assertEqual(training_export.export(session, out), 1)
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o600)  # holds manuscript text
        (line,) = out.read_text().splitlines()
        self.assertEqual(json.loads(line)["subdomains"], ["Strategy", "Entrepreneurship"])
        # The export is training data: the loader accepts it as is.
        self.assertEqual(len(dataset.load(out).rows), 1)

    def test_export_replaces_a_loose_file_with_an_owner_only_one(self):
        self.assertEqual(self.decide(action="approve").status_code, 200)
        out = self.tmp / "labels.jsonl"
        out.write_text("old")
        os.chmod(out, 0o644)
        with Session() as session:
            training_export.export(session, out)
        self.assertEqual(stat.S_IMODE(os.stat(out).st_mode), 0o600)
        self.assertNotEqual(out.read_text(), "old")
        self.assertEqual(list(self.tmp.glob("*.tmp")), [])

    def test_a_newer_file_version_replaces_the_older_decision(self):
        self.assertEqual(self.decide(action="approve").status_code, 200)  # decision on version 1
        with Session() as session:
            v2 = ManuscriptFile(submission_id="s2", version=2, storage_key=None, file_name="v2.pdf", size=1,
                                sha256=None, text="revised", created_at=datetime.now(timezone.utc))
            session.add(v2)
            session.flush()
            session.add(CorrectionLabel(submission_id="s2", file_id=v2.id, field="subdomains", ai_value=["Strategy"],
                                        human_value=["International Business"], model_version="m",
                                        created_at=datetime.now(timezone.utc)))
            session.commit()
        with Session() as session:
            out = self.tmp / "labels.jsonl"
            self.assertEqual(training_export.export(session, out), 1)  # one paper, one example
            self.assertEqual(training_export.summary(session)["papers"], 1)
        (line,) = out.read_text().splitlines()
        self.assertEqual(json.loads(line)["subdomains"], ["International Business"])
        self.assertEqual(len(dataset.load(out).rows), 1)  # and the loader keeps it

    def unsure_rerun(self):
        unsure = {"version": "v9", "labels": ["Strategy"], "confidence": 0.31, "consensus": False,
                  "scores": {"Strategy": 0.31}, "per_model": {"logreg": ["Strategy"], "mlp": ["Strategy"],
                                                               "boosting": ["Strategy"]}}
        with mock.patch.object(classifier, "predict", return_value=unsure):
            self.assertEqual(self.decide(action="rerun", reason="again").status_code, 200)

    def test_an_unsure_model_means_the_editor_must_choose(self):
        self.unsure_rerun()
        labels = self.c.get("/api/submissions/s2").json()["labels"]
        self.assertEqual((labels["subdomains"], labels["suggested"], labels["needsManual"]), ([], ["Strategy"], True))
        self.assertEqual(self.decide(action="approve").status_code, 422)  # nothing chosen
        self.assertEqual(self.decide(action="approve", subdomains=["Marketing"]).status_code, 422)  # not in the list
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.decide(action="approve", subdomains=["Entrepreneurship"]).status_code, 200)
        (row,) = self.rows()  # what the model guessed, beside what the editor chose
        self.assertEqual((row.ai_value, row.human_value, row.model_version), (["Strategy"], ["Entrepreneurship"], "v9"))
        done = self.c.get("/api/submissions/s2").json()
        self.assertEqual((done["labels"]["subdomains"], done["labels"]["needsManual"]), (["Entrepreneurship"], False))
        self.assertIn("labels assigned by hand", [a["event"] for a in done["audit"]])

    def test_only_listed_subdomains_are_accepted(self):
        self.assertEqual(self.decide(action="approve", subdomains=["Strategy", "Marketing"]).status_code, 422)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.decide(action="approve", subdomains=["Strategy", "Strategy"]).status_code, 200)
        (row,) = self.rows()
        self.assertEqual(row.human_value, ["Strategy"])

    def test_a_stale_stored_label_cannot_be_approved_by_omission(self):
        stale = {"version": "v9", "labels": ["Legacy Area"], "confidence": 0.9, "consensus": True,
                 "scores": {"Legacy Area": 0.9}, "per_model": {"logreg": ["Legacy Area"]}}
        with mock.patch.object(classifier, "predict", return_value=stale):
            self.assertEqual(self.decide(action="rerun", reason="again").status_code, 200)
        self.assertEqual(self.c.get("/api/submissions/s2").json()["labels"]["subdomains"], ["Legacy Area"])
        self.assertEqual(self.decide(action="approve").status_code, 422)  # nothing named: the stored label is checked
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.c.get("/api/submissions/s2").json()["state"], "CLASSIFICATION_REVIEW")
        self.assertEqual(self.decide(action="approve", subdomains=["Strategy"]).status_code, 200)
        (row,) = self.rows()
        self.assertEqual((row.ai_value, row.human_value), (["Legacy Area"], ["Strategy"]))

    def test_the_subdomain_list_is_served_to_editors_only(self):
        body = self.c.get("/api/taxonomy").json()
        self.assertEqual(body["subdomains"], NAMES)
        self.assertIn(TestClient(main.app).get("/api/taxonomy").status_code, (401, 403))

    def test_a_rejected_request_records_nothing(self):
        self.assertEqual(self.decide(action="approve", subdomains=["  "]).status_code, 422)
        self.assertEqual(self.rows(), [])

    def test_migration_round_trip(self):
        cfg = Config(BACKEND / "alembic.ini")
        command.downgrade(cfg, "0002")
        command.upgrade(cfg, "head")


if __name__ == "__main__":
    unittest.main()
