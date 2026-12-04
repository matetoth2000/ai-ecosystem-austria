"""Safety boundaries around re-serializing the one trusted private freeze."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research.company_model_studies import migrate_selected_model as migration


class SelectedModelMigrationTests(unittest.TestCase):
    def test_untrusted_completion_marker_rejected_before_unpickle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "complete.json").write_text('{"files":{}}')
            target = root / "new"
            with patch.object(migration.MacUnpickler, "load") as load:
                with self.assertRaisesRegex(ValueError, "verified Mac freeze"):
                    migration.migrate(root, target, root)
                load.assert_not_called()
            self.assertFalse(target.exists())

    def test_existing_destination_is_immutable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            destination = root / "model"
            destination.mkdir()
            existing = destination / "model.joblib"
            existing.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                migration.migrate(root / "source", destination, root)
            self.assertEqual(existing.read_bytes(), b"existing")
