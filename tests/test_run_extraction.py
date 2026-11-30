from __future__ import annotations

import gzip
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

from ai_ecosystem.calibration.company_modeling_sources import load_sources
from ai_ecosystem.db.init_db import init_database
from ai_ecosystem.extraction.config import evidence_markdown_path, load_extraction_config
from ai_ecosystem.extraction.run_extraction import (
    ExtractedDocument,
    ExtractionCandidate,
    build_parser,
    extract_links_from_html,
    populate_page_features,
    process_candidate,
    run_extraction,
    select_extraction_candidates,
)


def write_temp_config(project_root: Path) -> None:
    (project_root / "config").mkdir()
    (project_root / "db").mkdir()
    (project_root / "config" / "config.yaml").write_text(
        "\n".join(
            [
                "database:",
                "  path: db/test.sqlite",
                "extraction:",
                "  extraction_version: v_test",
                "  output_root: data/extracted",
                "  markdown_directory: markdown",
                "  text_directory: text",
                "  overwrite_existing: false",
            ]
        ),
        encoding="utf-8",
    )


def write_gzip_html(project_root: Path, relative_path: str, html: str) -> None:
    path = project_root / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wb") as file:
        file.write(html.encode("utf-8"))


def insert_scraped_page(
    connection: sqlite3.Connection,
    *,
    url: str,
    domain: str,
    html_path: str | None,
    scrape_status: str = "success",
) -> int:
    cursor = connection.execute(
        """
        INSERT INTO scraped_pages (url, domain, html_path, scrape_status)
        VALUES (?, ?, ?, ?)
        """,
        (url, domain, html_path, scrape_status),
    )
    return int(cursor.lastrowid)


def mark_markdown_backed(connection: sqlite3.Connection, root: Path, scrape_id: int) -> Path:
    config = load_extraction_config(root)
    path = evidence_markdown_path(config, scrape_id)
    connection.execute(
        "INSERT INTO extracted_pages (scraped_page_id, extraction_version, markdown_path) VALUES (?, ?, ?)",
        (scrape_id, config.extraction_version, str(path.relative_to(root.resolve()))),
    )
    return path


def insert_validation_sample_row(
    connection: sqlite3.Connection,
    *,
    sample_id: str,
    scraped_page_id: int,
    domain: str,
    url: str,
    discovery_page_type: str | None = "about",
) -> None:
    cursor = connection.execute(
        """
        INSERT INTO discovered_pages (
            domain,
            url,
            normalized_url,
            discovery_method,
            page_type_guess,
            priority,
            retained_at_discovery,
            discovery_run_id
        )
        VALUES (?, ?, ?, 'homepage', ?, 80, 1, 'test_run')
        """,
        (domain, url, url, discovery_page_type),
    )
    discovered_page_id = int(cursor.lastrowid)
    connection.execute(
        """
        UPDATE scraped_pages
        SET discovered_page_id = ?
        WHERE scraped_page_id = ?
        """,
        (discovered_page_id, scraped_page_id),
    )
    connection.execute(
        """
        INSERT INTO retention_validation_sample (
            sample_id,
            sample_version,
            sample_type,
            scraped_page_id,
            discovered_page_id,
            domain,
            url,
            retained_at_discovery,
            page_type_guess,
            priority,
            discovery_method,
            selection_reason
        )
        VALUES (?, 'v1', 'smoke', ?, ?, ?, ?, 1, 'about', 80, 'homepage', 'test')
        """,
        (sample_id, scraped_page_id, discovered_page_id, domain, url),
    )


class RunExtractionTest(unittest.TestCase):
    def test_page_feature_type_comes_from_linked_discovery_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            domain = "example.at"
            label_by_url = {
                "https://example.at/about": "about",
                "https://example.at/unknown": "unknown",
                "https://example.at/unlabeled": None,
                "https://example.at/candidate-only": None,
            }
            html_path = "data/raw/html/example.at/page.html.gz"
            write_gzip_html(project_root, html_path, "<html><body>Example text.</body></html>")
            with sqlite3.connect(db_path) as connection:
                connection.execute("INSERT INTO domains (domain) VALUES (?)", (domain,))
                for url, label in label_by_url.items():
                    scrape_id = insert_scraped_page(connection, url=url, domain=domain, html_path=html_path)
                    if url.endswith("/candidate-only"):
                        candidate_id = connection.execute(
                            """INSERT INTO candidate_pages (domain, url, normalized_url, page_type_guess)
                               VALUES (?, ?, ?, 'service')""",
                            (domain, url, url),
                        ).lastrowid
                        connection.execute(
                            "UPDATE scraped_pages SET candidate_page_id = ? WHERE scraped_page_id = ?",
                            (candidate_id, scrape_id),
                        )
                    else:
                        insert_validation_sample_row(
                            connection, sample_id="smoke_v1", scraped_page_id=scrape_id,
                            domain=domain, url=url, discovery_page_type=label,
                        )

            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                return_value=ExtractedDocument("Example text."),
            ):
                summary = run_extraction(project_root=project_root)

            with sqlite3.connect(db_path) as connection:
                features = dict(connection.execute(
                    """SELECT s.url, p.page_type_guess FROM scraped_pages AS s
                       JOIN extracted_pages AS e ON e.scraped_page_id = s.scraped_page_id
                       JOIN page_features AS p ON p.extracted_page_id = e.extracted_page_id
                       WHERE e.extraction_status = 'success'"""
                ))
                candidate_only_observations = connection.execute(
                    "SELECT COUNT(*) FROM discovered_pages WHERE normalized_url = ?",
                    ("https://example.at/candidate-only",),
                ).fetchone()[0]
            self.assertEqual(summary["successful"], 4)
            self.assertEqual(summary["failed"], 0)
            self.assertEqual(features, label_by_url)
            self.assertEqual(candidate_only_observations, 0)

    def test_malformed_link_url_is_skipped_while_valid_links_are_retained(self) -> None:
        candidate = ExtractionCandidate(
            scraped_page_id=1,
            domain="example.at",
            url="https://example.at/source",
            html_path="unused.html.gz",
        )
        links = extract_links_from_html(
            """
            <a href="https://example.at:+4314841413">Malformed telephone-like target</a>
            <a href="https://valid.example/path">Valid HTTPS target</a>
            """,
            candidate,
        )

        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["target_url"], "https://valid.example/path")
        self.assertEqual(links[0]["normalized_target_url"], "https://valid.example/path")

    def test_malformed_link_does_not_fail_page_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            html_path = "data/raw/html/example.at/malformed-link.html.gz"
            write_gzip_html(
                project_root,
                html_path,
                """
                <html><body>
                <a href="https://example.at:+4314841413">Broken</a>
                <a href="/valid">Valid</a>
                <main>Extracted content</main>
                </body></html>
                """,
            )
            with sqlite3.connect(db_path) as connection:
                insert_scraped_page(
                    connection,
                    url="https://example.at/source",
                    domain="example.at",
                    html_path=html_path,
                )
                connection.commit()

            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                return_value=ExtractedDocument("Extracted content"),
            ):
                summary = run_extraction(project_root=project_root)

            with sqlite3.connect(db_path) as connection:
                status = connection.execute("SELECT extraction_status FROM extracted_pages").fetchone()[0]
                stored_links = connection.execute(
                    "SELECT target_url FROM page_links ORDER BY link_order"
                ).fetchall()

            self.assertEqual(summary["successful"], 1)
            self.assertEqual(summary["failed"], 0)
            self.assertEqual(status, "success")
            self.assertEqual(stored_links, [("https://example.at/valid",)])

    def test_generic_domain_sample_selection_and_filter_intersection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            with sqlite3.connect(db_path) as connection:
                connection.row_factory = sqlite3.Row
                connection.execute(
                    "INSERT INTO sample_sets (sample_id, sample_name, created_at) VALUES (?, ?, ?)",
                    ("ai_enriched_v1", "AI enriched", "2026-08-30T00:00:00+00:00"),
                )
                connection.execute(
                    "INSERT INTO sample_sets (sample_id, sample_name, created_at) VALUES (?, ?, ?)",
                    ("other_sample", "Other", "2026-08-30T00:00:00+00:00"),
                )
                connection.executemany(
                    "INSERT INTO sample_domains (sample_id, domain, sample_rank) VALUES (?, ?, ?)",
                    [
                        ("ai_enriched_v1", "included.at", 1),
                        ("ai_enriched_v1", "also-included.at", 2),
                        ("other_sample", "excluded.at", 1),
                    ],
                )
                included_id = insert_scraped_page(
                    connection,
                    url="https://included.at/page",
                    domain="included.at",
                    html_path="data/raw/html/included.at/page.html.gz",
                )
                also_included_id = insert_scraped_page(
                    connection,
                    url="https://also-included.at/page",
                    domain="also-included.at",
                    html_path="data/raw/html/also-included.at/page.html.gz",
                )
                excluded_id = insert_scraped_page(
                    connection,
                    url="https://excluded.at/page",
                    domain="excluded.at",
                    html_path="data/raw/html/excluded.at/page.html.gz",
                )
                failed_id = insert_scraped_page(
                    connection,
                    url="https://included.at/failed",
                    domain="included.at",
                    html_path="data/raw/html/included.at/failed.html.gz",
                    scrape_status="timeout",
                )
                insert_validation_sample_row(
                    connection,
                    sample_id="smoke_v1",
                    scraped_page_id=included_id,
                    domain="included.at",
                    url="https://included.at/page",
                )
                connection.commit()

                selected = select_extraction_candidates(connection, domain_sample_id="ai_enriched_v1")
                selected_ids = [candidate.scraped_page_id for candidate in selected]
                intersected = select_extraction_candidates(
                    connection,
                    domain="included.at",
                    sample_id="smoke_v1",
                    domain_sample_id="ai_enriched_v1",
                )
                legacy_selected = select_extraction_candidates(connection, sample_id="smoke_v1")

                with self.assertRaisesRegex(ValueError, "Unknown domain sample_id"):
                    select_extraction_candidates(connection, domain_sample_id="missing_sample")

            self.assertEqual(selected_ids, [also_included_id, included_id])
            self.assertEqual([candidate.scraped_page_id for candidate in intersected], [included_id])
            self.assertEqual([candidate.scraped_page_id for candidate in legacy_selected], [included_id])
            self.assertNotIn(excluded_id, selected_ids)
            self.assertNotIn(failed_id, selected_ids)

    def test_generic_domain_sample_cli_argument(self) -> None:
        args = build_parser().parse_args(["--sample-id", "ai_enriched_v1"])
        self.assertEqual(args.domain_sample_id, "ai_enriched_v1")
        self.assertIsNone(args.sample_id)

    def test_successful_extraction_writes_canonical_evidence_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            html_path = "data/raw/html/example.at/page.html.gz"
            write_gzip_html(
                project_root,
                html_path,
                """
                <html><body><main>Hello world</main>
                <a href="/internal" rel="nofollow">Internal Link</a>
                <a href="https://external.at/x">External site</a>
                <a href="mailto:test@example.at">Mail us</a>
                </body></html>
                """,
            )
            with sqlite3.connect(db_path) as connection:
                scraped_page_id = insert_scraped_page(
                    connection,
                    url="https://example.at/a",
                    domain="example.at",
                    html_path=html_path,
                )
                connection.commit()

            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                return_value=ExtractedDocument(
                    markdown="# Hello **world**\n\n- item one",
                    language="en",
                    metadata={"author": "Example Author"},
                ),
            ) as extract_mock:
                summary = run_extraction(page_limit=10, project_root=project_root)

            with sqlite3.connect(db_path) as connection:
                row = connection.execute(
                    """
                    SELECT scraped_page_id, extraction_version, extraction_status, language,
                           extracted_at, markdown_path, text_path, metadata_path,
                           content_sha256, extraction_error, extraction_run_id
                    FROM extracted_pages
                    """
                ).fetchone()
                feature = connection.execute(
                    """
                    SELECT title, word_count, heading_count, headings, heading_hierarchy,
                           paragraph_count, language, markdown_path, text_path
                    FROM page_features
                    """
                ).fetchone()
                links = connection.execute(
                    """
                    SELECT target_url, normalized_target_url, target_domain,
                           normalized_target_domain, anchor_text, anchor_word_count,
                           rel_attribute, internal_external, is_internal, link_order
                    FROM page_links
                    ORDER BY link_order
                    """
                ).fetchall()
                run = connection.execute(
                    """
                    SELECT extraction_run_id, selected_pages, processed_pages,
                           successful_pages, skipped_pages, failed_pages, finished_at
                    FROM extraction_runs
                    """
                ).fetchone()

            self.assertEqual(summary["pages_selected"], 1)
            self.assertEqual(summary["processed"], 1)
            self.assertEqual(summary["successful"], 1)
            self.assertEqual(row[0], scraped_page_id)
            self.assertEqual(row[1], "v_test")
            self.assertEqual(row[2], "success")
            self.assertEqual(row[3], "en")
            self.assertIsNotNone(row[4])
            self.assertIsNone(row[5])
            text_path = project_root / row[6]
            metadata_path = project_root / row[7]
            self.assertEqual(text_path.name, "page.txt")
            self.assertEqual(metadata_path.name, "metadata.json")
            self.assertEqual(metadata_path.parent, text_path.parent)
            self.assertEqual(text_path.parent.parent.name, "000000")
            self.assertCountEqual(text_path.parent.iterdir(), [text_path, metadata_path])
            plain_text = text_path.read_text(encoding="utf-8").strip()
            self.assertEqual(plain_text, "Hello world\nitem one")
            expected_hash = hashlib.sha256(plain_text.encode("utf-8")).hexdigest()
            self.assertEqual(row[8], expected_hash)
            self.assertIsNone(row[9])
            self.assertEqual(row[10], summary["extraction_run_id"])
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["scraped_page_id"], scraped_page_id)
            self.assertEqual(metadata["url"], "https://example.at/a")
            self.assertEqual(metadata["domain"], "example.at")
            self.assertEqual(metadata["extraction_version"], "v_test")
            self.assertEqual(metadata["language"], "en")
            self.assertIsNone(metadata["markdown_filename"])
            self.assertEqual(metadata["text_filename"], "page.txt")
            self.assertEqual(metadata["content_sha256"], expected_hash)
            self.assertEqual(metadata["word_count"], 4)
            self.assertEqual(metadata["trafilatura_metadata"]["author"], "Example Author")
            self.assertEqual(feature[0], None)
            self.assertEqual(feature[1], 4)
            self.assertEqual(feature[2], 1)
            self.assertEqual(json.loads(feature[3]), ["Hello world"])
            self.assertEqual(json.loads(feature[4]), [{"level": 1, "text": "Hello world"}])
            self.assertEqual(feature[5], 1)
            self.assertEqual(feature[6], "en")
            self.assertIsNone(feature[7])
            self.assertEqual(feature[8], row[6])
            self.assertEqual(len(links), 2)
            self.assertEqual(links[0][1], "https://example.at/internal")
            self.assertEqual(links[0][2], "example.at")
            self.assertEqual(links[0][3], "example.at")
            self.assertEqual(links[0][4], "Internal Link")
            self.assertEqual(links[0][5], 2)
            self.assertEqual(links[0][6], "nofollow")
            self.assertEqual(links[0][7], "internal")
            self.assertEqual(links[0][8], 1)
            self.assertEqual(links[0][9], 1)
            self.assertEqual(links[1][3], "external.at")
            self.assertEqual(links[1][7], "external")
            self.assertEqual(links[1][8], 0)
            self.assertEqual(run[0], summary["extraction_run_id"])
            self.assertEqual(run[1], 1)
            self.assertEqual(run[2], 1)
            self.assertEqual(run[3], 1)
            self.assertEqual(run[4], 0)
            self.assertEqual(run[5], 0)
            self.assertIsNotNone(run[6])
            extract_mock.assert_called_once()

    def test_fresh_features_match_saved_evidence_without_rereading_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            write_temp_config(root)
            db = init_database(root)
            config = load_extraction_config(root)
            html_path = "data/raw/html/example.at/page.html.gz"
            write_gzip_html(root, html_path, "<html><body>Example</body></html>")
            url = "https://example.at/page"
            title = "Title with\rnewline"
            document = ExtractedDocument(
                markdown="  # First\r\n\r\nParagraph one.\r\r## Second\r\n\r\nParagraph two.  ",
                metadata={"title": "Unused nested title", "language": "de"},
            )
            evidence_filenames = {"page.md", "page.txt", "metadata.json"}
            saved_read_text = Path.read_text
            reads = []

            def track_read(path, *args, **kwargs):
                if path.name in evidence_filenames:
                    reads.append(path.name)
                return saved_read_text(path, *args, **kwargs)

            with sqlite3.connect(db) as connection:
                connection.row_factory = sqlite3.Row
                scrape_id = insert_scraped_page(connection, url=url, domain="example.at", html_path=html_path)
                mark_markdown_backed(connection, root, scrape_id)
                candidate = ExtractionCandidate(scrape_id, "example.at", url, html_path, title)
                with (
                    patch("ai_ecosystem.extraction.run_extraction.extract_html_content", return_value=document),
                    patch.object(Path, "read_text", track_read),
                ):
                    result = process_candidate(root, connection, candidate, config, False, "fixture")
                    self.assertEqual(result.status, "success")
                    self.assertEqual(reads, [])
                    in_memory = dict(connection.execute("SELECT * FROM page_features").fetchone())

                    populate_page_features(connection, root, result, config.extraction_version)
                    self.assertCountEqual(reads, evidence_filenames)
                    from_disk = dict(connection.execute("SELECT * FROM page_features").fetchone())

            self.assertEqual(in_memory, from_disk)
            self.assertEqual(in_memory["title"], title)
            self.assertIsNone(in_memory["language"])
            self.assertEqual(json.loads(in_memory["headings"]), ["First", "Second"])
            self.assertEqual(json.loads(in_memory["heading_hierarchy"]), [
                {"level": 1, "text": "First"}, {"level": 2, "text": "Second"},
            ])
            self.assertEqual(in_memory["paragraph_count"], 3)

    def test_malformed_html_failure_is_recorded_and_run_continues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            write_gzip_html(project_root, "data/raw/html/example.at/bad.html.gz", "<html><body>")
            write_gzip_html(project_root, "data/raw/html/example.at/good.html.gz", "<html><body>good</body></html>")
            with sqlite3.connect(db_path) as connection:
                insert_scraped_page(
                    connection,
                    url="https://example.at/a",
                    domain="example.at",
                    html_path="data/raw/html/example.at/bad.html.gz",
                )
                insert_scraped_page(
                    connection,
                    url="https://example.at/b",
                    domain="example.at",
                    html_path="data/raw/html/example.at/good.html.gz",
                )
                connection.commit()

            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                side_effect=[RuntimeError("parser failed"), ExtractedDocument("good")],
            ):
                summary = run_extraction(project_root=project_root)

            with sqlite3.connect(db_path) as connection:
                rows = connection.execute(
                    "SELECT extraction_status, extraction_error FROM extracted_pages ORDER BY scraped_page_id"
                ).fetchall()

            self.assertEqual(summary["processed"], 2)
            self.assertEqual(summary["successful"], 1)
            self.assertEqual(summary["failed"], 1)
            self.assertEqual(rows[0][0], "failed")
            self.assertIn("extraction_error", rows[0][1])
            self.assertEqual(rows[1][0], "success")

    def test_empty_html_and_empty_extraction_are_recorded_as_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            write_gzip_html(project_root, "data/raw/html/example.at/empty.html.gz", "")
            with sqlite3.connect(db_path) as connection:
                insert_scraped_page(
                    connection,
                    url="https://example.at/empty",
                    domain="example.at",
                    html_path="data/raw/html/example.at/empty.html.gz",
                )
                connection.commit()

            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                side_effect=ValueError("empty extraction"),
            ):
                summary = run_extraction(project_root=project_root)

            with sqlite3.connect(db_path) as connection:
                row = connection.execute(
                    "SELECT extraction_status, extraction_error FROM extracted_pages"
                ).fetchone()

            self.assertEqual(summary["failed"], 1)
            self.assertEqual(row[0], "failed")
            self.assertIn("empty_extraction", row[1])

    def test_unreadable_gzip_and_missing_html_are_recorded_as_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            bad_path = project_root / "data/raw/html/example.at/not_gzip.html.gz"
            bad_path.parent.mkdir(parents=True, exist_ok=True)
            bad_path.write_text("not gzip", encoding="utf-8")
            with sqlite3.connect(db_path) as connection:
                insert_scraped_page(
                    connection,
                    url="https://example.at/missing",
                    domain="example.at",
                    html_path="data/raw/html/example.at/missing.html.gz",
                )
                insert_scraped_page(
                    connection,
                    url="https://example.at/not-gzip",
                    domain="example.at",
                    html_path="data/raw/html/example.at/not_gzip.html.gz",
                )
                connection.commit()

            summary = run_extraction(project_root=project_root)

            with sqlite3.connect(db_path) as connection:
                errors = [
                    row[0]
                    for row in connection.execute(
                        "SELECT extraction_error FROM extracted_pages ORDER BY scraped_page_id"
                    )
                ]

            self.assertEqual(summary["failed"], 2)
            self.assertIn("missing_html", errors[0])
            self.assertIn("unreadable_gzip", errors[1])

    def test_rerun_and_force_refresh_preserve_evidence_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            html_path = "data/raw/html/example.at/page.html.gz"
            write_gzip_html(project_root, html_path, "<html><body>Hello</body></html>")
            with sqlite3.connect(db_path) as connection:
                new_id = insert_scraped_page(
                    connection,
                    url="https://example.at/a",
                    domain="example.at",
                    html_path=html_path,
                )
                legacy_id = insert_scraped_page(
                    connection,
                    url="https://example.at/b",
                    domain="example.at",
                    html_path=html_path,
                )
                legacy_markdown = mark_markdown_backed(connection, project_root, legacy_id)
                connection.execute(
                    "INSERT INTO firms(bvd_id, firm_name, normalized_domain) VALUES ('C1', 'Example Co', 'example.at')"
                )
                connection.commit()

            html = "<html><body>Hello</body></html>"

            def metadata_for_mode(_html: str, *, extensive: bool) -> SimpleNamespace:
                return SimpleNamespace(language="en", date="2020-03-01" if extensive else None)

            with (
                patch("trafilatura.extract", return_value="# Hello\n\nFirst version") as extract_mock,
                patch("trafilatura.extract_metadata", side_effect=metadata_for_mode) as metadata_mock,
            ):
                first = run_extraction(project_root=project_root)
                with patch("ai_ecosystem.extraction.run_extraction.atomic_write_text") as evidence_write:
                    second = run_extraction(project_root=project_root)
                evidence_write.assert_not_called()
                extract_mock.return_value = "# Refreshed\n\n## Details\n\nNew text"
                forced = run_extraction(project_root=project_root, force_refresh=True)

            with sqlite3.connect(db_path) as connection:
                connection.row_factory = sqlite3.Row
                rows = connection.execute(
                    """SELECT e.scraped_page_id, e.markdown_path, e.text_path, e.metadata_path,
                              e.content_sha256, pf.headings, pf.heading_hierarchy
                       FROM extracted_pages e JOIN page_features pf USING (extracted_page_id)
                       ORDER BY e.scraped_page_id"""
                ).fetchall()

            self.assertEqual(first["successful"], 2)
            self.assertEqual((second["processed"], second["skipped"]), (0, 2))
            self.assertEqual(forced["successful"], 2)
            self.assertEqual(extract_mock.call_count, 4)
            self.assertEqual(metadata_mock.call_args_list, [call(html, extensive=False), call(html, extensive=True)] * 2)
            self.assertEqual([r["scraped_page_id"] for r in rows], [new_id, legacy_id])
            self.assertIsNone(rows[0]["markdown_path"])
            self.assertEqual(project_root.resolve() / rows[1]["markdown_path"], legacy_markdown)
            self.assertEqual(legacy_markdown.read_bytes(), b"# Refreshed\n\n## Details\n\nNew text\n")
            self.assertEqual(list((project_root.resolve() / "data/extracted").rglob("page.md")), [legacy_markdown])
            for row, markdown_filename in zip(rows, (None, "page.md")):
                text = (project_root / row["text_path"]).read_bytes()
                self.assertEqual(text, b"Refreshed\nDetails\n\nNew text\n")
                self.assertEqual(row["content_sha256"], hashlib.sha256(text.strip()).hexdigest())
                self.assertEqual(json.loads(row["headings"]), ["Refreshed", "Details"])
                self.assertEqual(json.loads(row["heading_hierarchy"]), [
                    {"level": 1, "text": "Refreshed"}, {"level": 2, "text": "Details"},
                ])
                metadata = json.loads((project_root / row["metadata_path"]).read_bytes())
                self.assertEqual(metadata["markdown_filename"], markdown_filename)
                self.assertIsNone(metadata["title"])
                self.assertEqual(metadata["language"], "en")
                self.assertEqual(metadata["trafilatura_metadata"].get("date"), "2020-03-01" if markdown_filename else None)

            sources = load_sources(db_path, project_root, {"extraction_version": "v_test"}, company_ids=["C1"])
            self.assertEqual(sources["errors"], [])
            for page, row in zip(sources["pages"], rows):
                self.assertEqual(page["scraped_page_id"], row["scraped_page_id"])
                self.assertEqual(page["title_source"], "metadata_or_acquisition")
                self.assertEqual(page["title"], "")
                self.assertEqual(json.loads(page["headings"]), ["Refreshed", "Details"])
                self.assertIn(row["metadata_path"], sources["source_hashes"])

    def test_retry_incomplete_evidence_in_both_formats(self) -> None:
        for legacy in (False, True):
            with self.subTest(legacy=legacy), tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                write_temp_config(root)
                db = init_database(root)
                html = "data/raw/html/example.at/page.html.gz"
                write_gzip_html(root, html, "<html><body>Hello</body></html>")
                with sqlite3.connect(db) as connection:
                    scrape_id = insert_scraped_page(connection, url="https://example.at/", domain="example.at", html_path=html)
                    if legacy:
                        mark_markdown_backed(connection, root, scrape_id)

                document = ExtractedDocument("# Hello\n\nParagraph", "en")
                with patch("ai_ecosystem.extraction.run_extraction.extract_html_content", return_value=document) as extract:
                    self.assertEqual(run_extraction(project_root=root)["successful"], 1)
                    paths = sorted((root / "data/extracted/pages").glob("*/*/*"))
                    self.assertEqual(len(paths), 3 if legacy else 2)
                    for path in paths:
                        with self.subTest(missing=path.name):
                            original = path.read_bytes()
                            path.unlink()
                            self.assertEqual(run_extraction(project_root=root)["successful"], 1)
                            if path.name == "metadata.json":
                                self.assertEqual(json.loads(path.read_bytes())["markdown_filename"], "page.md" if legacy else None)
                            else:
                                self.assertEqual(path.read_bytes(), original)
                    for sql in ("UPDATE extracted_pages SET content_sha256=NULL", "UPDATE page_features SET feature_version='stale'"):
                        with sqlite3.connect(db) as connection:
                            connection.execute(sql)
                        self.assertEqual(run_extraction(project_root=root)["successful"], 1)

                    extract.side_effect = ValueError("fixture extraction failure")
                    self.assertEqual(run_extraction(project_root=root, force_refresh=True)["failed"], 1)
                    with sqlite3.connect(db) as connection:
                        failed_path = connection.execute("SELECT markdown_path FROM extracted_pages").fetchone()[0]
                        self.assertEqual(failed_path is not None, legacy)
                        if legacy:
                            # Older versions cleared the extraction path on failure.
                            connection.execute("UPDATE extracted_pages SET markdown_path=NULL")
                    extract.side_effect = None
                    self.assertEqual(run_extraction(project_root=root)["successful"], 1)
                    self.assertEqual(run_extraction(project_root=root)["skipped"], 1)

                with sqlite3.connect(db) as connection:
                    path, status = connection.execute("SELECT markdown_path, extraction_status FROM extracted_pages").fetchone()
                self.assertEqual(status, "success")
                self.assertEqual(path is not None, legacy)

    def test_page_limit_domain_filter_and_deterministic_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            for index, (domain, url) in enumerate(
                [
                    ("b.at", "https://b.at/2"),
                    ("a.at", "https://a.at/2"),
                    ("a.at", "https://a.at/1"),
                    ("a.at", "https://a.at/3"),
                ],
                start=1,
            ):
                html_path = f"data/raw/html/{domain}/{index}.html.gz"
                write_gzip_html(project_root, html_path, f"<html><body>{url}</body></html>")
                with sqlite3.connect(db_path) as connection:
                    insert_scraped_page(connection, url=url, domain=domain, html_path=html_path)
                    connection.commit()

            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                return_value=ExtractedDocument("content"),
            ):
                summary = run_extraction(project_root=project_root, page_limit=2, domain="a.at")

            with sqlite3.connect(db_path) as connection:
                urls = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT s.url
                        FROM extracted_pages e
                        JOIN scraped_pages s ON s.scraped_page_id = e.scraped_page_id
                        ORDER BY s.domain, s.url, s.scraped_page_id
                        """
                    )
                ]

            self.assertEqual(summary["pages_selected"], 2)
            self.assertEqual(urls, ["https://a.at/1", "https://a.at/2"])

    def test_sample_selection_progress_and_run_tracking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            inserted: list[int] = []
            with sqlite3.connect(db_path) as connection:
                for index, sample_id in enumerate(["smoke_v1", "smoke_v1", "other_v1"], start=1):
                    domain = f"example{index}.at"
                    url = f"https://{domain}/page"
                    html_path = f"data/raw/html/{domain}/page.html.gz"
                    write_gzip_html(project_root, html_path, f"<html><body>{domain}</body></html>")
                    scraped_page_id = insert_scraped_page(
                        connection,
                        url=url,
                        domain=domain,
                        html_path=html_path,
                    )
                    insert_validation_sample_row(
                        connection,
                        sample_id=sample_id,
                        scraped_page_id=scraped_page_id,
                        domain=domain,
                        url=url,
                    )
                    inserted.append(scraped_page_id)
                connection.commit()

            output = io.StringIO()
            with patch(
                "ai_ecosystem.extraction.run_extraction.extract_html_content",
                return_value=ExtractedDocument("# Heading\n\nSample text", "en"),
            ):
                with redirect_stdout(output):
                    summary = run_extraction(
                        project_root=project_root,
                        sample_id="smoke_v1",
                        progress_every=1,
                    )

            with sqlite3.connect(db_path) as connection:
                run = connection.execute(
                    """
                    SELECT sample_id, selected_pages, processed_pages, successful_pages,
                           skipped_pages, failed_pages, finished_at
                    FROM extraction_runs
                    WHERE extraction_run_id = ?
                    """,
                    (summary["extraction_run_id"],),
                ).fetchone()
                extracted_ids = [
                    row[0]
                    for row in connection.execute(
                        """
                        SELECT scraped_page_id
                        FROM extracted_pages
                        ORDER BY scraped_page_id
                        """
                    )
                ]

            self.assertEqual(summary["sample_id"], "smoke_v1")
            self.assertEqual(summary["pages_selected"], 2)
            self.assertEqual(run[0], "smoke_v1")
            self.assertEqual(run[1], 2)
            self.assertEqual(run[2], 2)
            self.assertEqual(run[3], 2)
            self.assertEqual(run[4], 0)
            self.assertEqual(run[5], 0)
            self.assertIsNotNone(run[6])
            self.assertEqual(extracted_ids, inserted[:2])
            self.assertIn("Progress: 1/2", output.getvalue())
            self.assertIn("ETA:", output.getvalue())


if __name__ == "__main__":
    unittest.main()
