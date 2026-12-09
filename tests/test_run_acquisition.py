from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from ai_ecosystem.acquisition import html_fetcher, run_acquisition as acquisition_runner
from ai_ecosystem.acquisition.html_fetcher import CandidatePage, FetchResult, upsert_scraped_page
from ai_ecosystem.db.init_db import init_database


def write_temp_config(project_root: Path) -> None:
    (project_root / "config").mkdir()
    (project_root / "db").mkdir()
    (project_root / "logs").mkdir()
    (project_root / "config" / "config.yaml").write_text(
        "\n".join(
            [
                "database:",
                "  path: db/test.sqlite",
                "",
                "acquisition:",
                "  timeout_seconds: 1",
                "  retry_count: 0",
                "  max_workers: 1",
                "  skip_existing: true",
                "  force_refresh: false",
                "  progress_log_every_n_pages: 1",
                "",
                "discovery:",
                '  user_agent: "TestBot/0.1"',
            ]
        ),
        encoding="utf-8",
    )


def insert_sample(connection: sqlite3.Connection, sample_id: str, domains: list[str]) -> None:
    connection.execute(
        """
        INSERT INTO sample_sets (
            sample_id,
            sample_name,
            sample_size,
            created_at
        )
        VALUES (?, ?, ?, '2026-06-07T10:00:00+00:00')
        """,
        (sample_id, sample_id, len(domains)),
    )
    for index, domain in enumerate(domains, start=1):
        connection.execute("INSERT OR IGNORE INTO domains (domain) VALUES (?)", (domain,))
        connection.execute(
            "INSERT INTO sample_domains (sample_id, domain, sample_rank) VALUES (?, ?, ?)",
            (sample_id, domain, index),
        )


def insert_discovered(
    connection: sqlite3.Connection,
    domain: str,
    url: str,
    normalized_url: str,
    *,
    retained: int = 0,
    priority: int = 3,
    method: str = "sitemap",
) -> int:
    return connection.execute(
        """
        INSERT INTO discovered_pages (
            domain,
            url,
            normalized_url,
            discovery_method,
            page_type_guess,
            priority,
            url_depth,
            retained_at_discovery,
            discovery_run_id
        )
        VALUES (?, ?, ?, ?, 'news', ?, 1, ?, 'run_discovery')
        """,
        (domain, url, normalized_url, method, priority, retained),
    ).lastrowid


def insert_candidate(
    connection: sqlite3.Connection,
    domain: str,
    url: str,
    normalized_url: str,
    *,
    discovery_run_id: str = "run_discovery",
) -> int:
    return connection.execute(
        """
        INSERT INTO candidate_pages (
            domain,
            url,
            normalized_url,
            discovery_method,
            page_type_guess,
            priority,
            url_depth,
            discovery_run_id
        )
        VALUES (?, ?, ?, 'homepage', 'homepage', 8, 0, ?)
        """,
        (domain, url, normalized_url, discovery_run_id),
    ).lastrowid


def successful_result(candidate: CandidatePage, acquisition_run_id: str) -> FetchResult:
    return FetchResult(
        candidate_page_id=candidate.candidate_page_id,
        discovered_page_id=candidate.discovered_page_id,
        url=candidate.url,
        final_url=candidate.url,
        domain=candidate.domain,
        http_status=200,
        content_type="text/html",
        content_length=42,
        fetched_at="2026-06-07T10:00:00+00:00",
        html_path=f"data/raw/html/{candidate.domain}/test.html.gz",
        scrape_status="success",
        error_message=None,
        title="Test",
        meta_description="Description",
        canonical_url=candidate.normalized_url,
        language="en",
        word_count_estimate=2,
        redirect_count=0,
        acquisition_run_id=acquisition_run_id,
    )


def fetch_successful_html(candidate, root, run_id, *_args):
    path = html_fetcher.html_storage_path(root, candidate.domain, candidate.normalized_url)
    html_fetcher.save_compressed_html(path, b"<html>fixture</html>")
    return replace(successful_result(candidate, run_id), html_path=str(path.relative_to(root)))


def timeout_result(candidate: CandidatePage, acquisition_run_id: str) -> FetchResult:
    return FetchResult(
        candidate_page_id=candidate.candidate_page_id,
        discovered_page_id=candidate.discovered_page_id,
        url=candidate.url,
        final_url=None,
        domain=candidate.domain,
        http_status=None,
        content_type=None,
        content_length=None,
        fetched_at="2026-06-07T10:00:00+00:00",
        html_path=None,
        scrape_status="timeout",
        error_message="timed out",
        title=None,
        meta_description=None,
        canonical_url=None,
        language=None,
        word_count_estimate=None,
        redirect_count=0,
        acquisition_run_id=acquisition_run_id,
    )


def run_quietly(*args, **kwargs) -> dict[str, object]:
    with redirect_stdout(StringIO()):
        return acquisition_runner.run_acquisition(*args, **kwargs)


def run_with_output(*args, **kwargs) -> tuple[dict[str, object], str]:
    output = StringIO()
    with redirect_stdout(output):
        summary = acquisition_runner.run_acquisition(*args, **kwargs)
    return summary, output.getvalue()


class RunAcquisitionTest(unittest.TestCase):
    def test_discovered_scope_uses_deterministic_max_pages_and_tracks_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            with sqlite3.connect(db_path) as connection:
                insert_sample(connection, "sample_test", ["b.example", "a.example"])
                insert_discovered(connection, "b.example", "https://b.example/z", "https://b.example/z")
                insert_discovered(connection, "a.example", "https://a.example/b", "https://a.example/b")
                insert_discovered(connection, "a.example", "https://a.example/a", "https://a.example/a")
                connection.commit()

            seen_urls: list[str] = []

            def fake_fetch(candidate, _project_root, acquisition_run_id, *_args):
                seen_urls.append(candidate.normalized_url)
                return successful_result(candidate, acquisition_run_id)

            with patch("ai_ecosystem.acquisition.run_acquisition.fetch_candidate_page", side_effect=fake_fetch):
                summary = run_quietly(
                    sample_id="sample_test",
                    fetch_scope="discovered",
                    max_pages=2,
                    project_root=project_root,
                )

            self.assertEqual(seen_urls, ["https://a.example/a", "https://a.example/b"])
            self.assertEqual(summary["pages_attempted"], 2)
            self.assertEqual(summary["pages_fetched"], 2)
            self.assertEqual(summary["pages_failed"], 0)

            with sqlite3.connect(db_path) as connection:
                run_row = connection.execute(
                    """
                    SELECT sample_id, fetch_scope, completed_at, pages_attempted, pages_fetched,
                           pages_failed, success_rate
                    FROM acquisition_runs
                    WHERE acquisition_run_id = ?
                    """,
                    (summary["acquisition_run_id"],),
                ).fetchone()
                scraped_count = connection.execute("SELECT COUNT(*) FROM scraped_pages").fetchone()[0]

            self.assertEqual(run_row[0], "sample_test")
            self.assertEqual(run_row[1], "discovered")
            self.assertIsNotNone(run_row[2])
            self.assertEqual(run_row[3:6], (2, 2, 0))
            self.assertEqual(run_row[6], 100.0)
            self.assertEqual(scraped_count, 2)

    def test_both_clis_reject_retained_scope_before_running_acquisition(self) -> None:
        for entry_point in (acquisition_runner, html_fetcher):
            with self.subTest(entry_point=entry_point.__name__):
                error_output = StringIO()
                with (
                    patch.object(sys, "argv", [entry_point.__name__, "--fetch-scope", "retained"]),
                    patch.object(entry_point, "run_acquisition") as run,
                    redirect_stderr(error_output),
                    self.assertRaises(SystemExit) as error,
                ):
                    entry_point.main()
                self.assertEqual(error.exception.code, 2)
                self.assertIn("invalid choice: 'retained' (choose from 'discovered')", error_output.getvalue())
                run.assert_not_called()

    def test_both_runners_reject_retained_scope_before_accessing_database_or_fetching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            config_path = project_root / "config" / "config.yaml"
            config = config_path.read_text(encoding="utf-8")
            for entry_point in (acquisition_runner, html_fetcher):
                with (
                    self.subTest(entry_point=entry_point.__name__),
                    patch.object(entry_point, "find_project_root", return_value=project_root),
                    patch.object(entry_point, "resolve_database_path") as resolve_db,
                    patch.object(entry_point, "fetch_candidate_page") as fetch,
                ):
                    config_path.write_text(config, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "--fetch-scope only accepts 'discovered'"):
                        entry_point.run_acquisition(sample_id="sample_test", fetch_scope="retained")

                    config_path.write_text(
                        config.replace("acquisition:\n", "acquisition:\n  fetch_scope: retained\n"),
                        encoding="utf-8",
                    )
                    with self.assertRaisesRegex(ValueError, r"acquisition\.fetch_scope only accepts 'discovered'"):
                        entry_point.run_acquisition(sample_id="sample_test", fetch_scope="discovered")

                    resolve_db.assert_not_called()
                    fetch.assert_not_called()

    def test_both_runners_preserve_scrape_retention_values_and_identity(self) -> None:
        for entry_point in (acquisition_runner, html_fetcher):
            with self.subTest(entry_point=entry_point.__name__), tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                write_temp_config(root)
                db = init_database(root)
                domain = "example.com"
                urls = [f"https://{domain}/{path}" for path in ("discarded", "retained", "unknown")]
                with sqlite3.connect(db) as connection:
                    insert_sample(connection, "trial", [domain])
                    for url in urls:
                        insert_discovered(connection, domain, url, url)

                def scrapes():
                    with sqlite3.connect(db) as connection:
                        return connection.execute(
                            """SELECT scraped_page_id, discovered_page_id, retained_at_discovery, acquisition_run_id
                               FROM scraped_pages ORDER BY url"""
                        ).fetchall()

                with (
                    patch.object(entry_point, "find_project_root", return_value=root),
                    patch.object(entry_point, "fetch_candidate_page", side_effect=fetch_successful_html) as fetch,
                    redirect_stdout(StringIO()),
                ):
                    entry_point.run_acquisition(sample_id="trial", fetch_scope="discovered")
                    self.assertEqual(fetch.call_count, 3)
                    self.assertEqual([row[2] for row in scrapes()], [None, None, None])

                    with sqlite3.connect(db) as connection:
                        connection.executemany(
                            "UPDATE scraped_pages SET retained_at_discovery = ? WHERE url = ?",
                            [(0, urls[0]), (1, urls[1])],
                        )
                    historical = scrapes()

                    fetch.reset_mock()
                    entry_point.run_acquisition(sample_id="trial", fetch_scope="discovered")
                    fetch.assert_not_called()
                    self.assertEqual(scrapes(), historical)

                    missing_path = html_fetcher.html_storage_path(root, domain, urls[0])
                    missing_path.unlink()
                    entry_point.run_acquisition(sample_id="trial", fetch_scope="discovered")
                    fetch.assert_called_once()
                    self.assertEqual(fetch.call_args.args[0].normalized_url, urls[0])
                    retried = scrapes()
                    self.assertEqual([row[:3] for row in retried], [row[:3] for row in historical])
                    self.assertNotEqual(retried[0][3], historical[0][3])

                    fetch.reset_mock()
                    entry_point.run_acquisition(sample_id="trial", fetch_scope="discovered", force_refresh=True)
                    self.assertEqual(fetch.call_count, 3)
                    refreshed = scrapes()
                    self.assertEqual([row[:3] for row in refreshed], [row[:3] for row in historical])
                    self.assertEqual([row[2] for row in refreshed], [0, 1, None])
                    self.assertTrue(all(old[3] != new[3] for old, new in zip(retried, refreshed, strict=True)))

    def test_skip_existing_does_not_refetch_successful_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            with sqlite3.connect(db_path) as connection:
                insert_sample(connection, "sample_test", ["example.com"])
                discovered_id = insert_discovered(
                    connection,
                    "example.com",
                    "https://example.com",
                    "https://example.com",
                    retained=1,
                )
                old_result = FetchResult(
                    candidate_page_id=None,
                    discovered_page_id=discovered_id,
                    url="https://example.com",
                    final_url="https://example.com",
                    domain="example.com",
                    http_status=200,
                    content_type="text/html",
                    content_length=10,
                    fetched_at="2026-06-07T09:00:00+00:00",
                    html_path="data/raw/html/example.com/old.html.gz",
                    scrape_status="success",
                    error_message=None,
                    title="Old",
                    meta_description=None,
                    canonical_url="https://example.com",
                    language="en",
                    word_count_estimate=1,
                    redirect_count=0,
                    acquisition_run_id="old_run",
                )
                upsert_scraped_page(connection, old_result)
                html_fetcher.save_compressed_html(project_root / old_result.html_path, b"<html/>")
                connection.commit()

            with patch("ai_ecosystem.acquisition.run_acquisition.fetch_candidate_page") as fetch_mock:
                summary, output = run_with_output(
                    sample_id="sample_test",
                    fetch_scope="discovered",
                    max_pages=1,
                    project_root=project_root,
                )

            fetch_mock.assert_not_called()
            self.assertEqual(summary["pages_selected"], 1)
            self.assertEqual(summary["pages_attempted"], 0)
            self.assertEqual(summary["pages_fetched"], 0)
            self.assertEqual(summary["pages_failed"], 0)
            self.assertEqual(summary["pages_skipped"], 1)
            self.assertIn("Skipped: 1", output)
            with sqlite3.connect(db_path) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM scraped_pages").fetchone()[0], 1)

            (project_root / old_result.html_path).unlink()
            with patch.object(acquisition_runner, "fetch_candidate_page", side_effect=fetch_successful_html) as fetch:
                retry = run_quietly("sample_test", "discovered", project_root=project_root)
            fetch.assert_called_once()
            self.assertEqual(retry["pages_fetched"], 1)
            self.assertEqual(retry["pages_skipped"], 0)

    def test_rediscovery_reuses_only_successful_html_on_disk(self) -> None:
        for status, file_present, force, expect_skip in (
            ("success", True, False, True),
            ("success", False, False, False),
            ("timeout", True, False, False),
            ("success", True, True, False),
        ):
            with self.subTest(status=status, present=file_present, force=force), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write_temp_config(root)
                db = init_database(root)
                domain = "example.com"
                url = "https://example.com/shared"
                with sqlite3.connect(db) as conn:
                    insert_sample(conn, "trial", [domain])
                    old_id = insert_discovered(conn, domain, url + "/?utm_source=old", url, retained=1)
                    conn.execute("UPDATE discovered_pages SET discovery_run_id='old'")
                    new_id = insert_discovered(conn, domain, url, url, method="homepage")
                    candidate_id = insert_candidate(conn, domain, url, url, discovery_run_id="old")
                    scrape_id = conn.execute(
                        """INSERT INTO scraped_pages(candidate_page_id, discovered_page_id, domain, url, scrape_status, html_path)
                           VALUES (?, ?, ?, ?, ?, 'saved.html.gz')""",
                        (candidate_id, old_id, domain, url + "/?utm_source=old", status),
                    ).lastrowid
                if file_present:
                    html_fetcher.save_compressed_html(root / "saved.html.gz", b"<html/>")
                with patch.object(acquisition_runner, "fetch_candidate_page", side_effect=fetch_successful_html) as fetch:
                    summary = run_quietly("trial", "discovered", force_refresh=force, project_root=root)
                self.assertEqual(summary["pages_skipped"], int(expect_skip))
                if expect_skip:
                    fetch.assert_not_called()
                    with sqlite3.connect(db) as conn:
                        self.assertEqual(conn.execute(
                            "SELECT scraped_page_id, discovered_page_id, candidate_page_id FROM scraped_pages"
                        ).fetchall(), [(scrape_id, old_id, candidate_id)])
                else:
                    fetch.assert_called_once()
                    selected = fetch.call_args.args[0]
                    self.assertEqual((selected.discovered_page_id, selected.candidate_page_id), (new_id, None))

    def test_failures_are_recorded_and_logged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            with sqlite3.connect(db_path) as connection:
                insert_sample(connection, "sample_test", ["example.com"])
                insert_discovered(connection, "example.com", "https://example.com", "https://example.com")
                connection.commit()

            def fake_fetch(candidate, _project_root, acquisition_run_id, *_args):
                return timeout_result(candidate, acquisition_run_id)

            with patch("ai_ecosystem.acquisition.run_acquisition.fetch_candidate_page", side_effect=fake_fetch):
                summary = run_quietly(
                    sample_id="sample_test",
                    fetch_scope="discovered",
                    max_pages=1,
                    project_root=project_root,
                )

            self.assertEqual(summary["pages_fetched"], 0)
            self.assertEqual(summary["pages_failed"], 1)
            log_path = project_root / "logs" / f"acquisition_{summary['acquisition_run_id']}.log"
            self.assertTrue(log_path.exists())
            self.assertIn("status=timeout", log_path.read_text(encoding="utf-8"))
            with sqlite3.connect(db_path) as connection:
                row = connection.execute("SELECT scrape_status FROM scraped_pages").fetchone()
            self.assertEqual(row[0], "timeout")

    def test_run_finalizes_acquisition_row_when_executor_submission_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            project_root = Path(tmp_dir)
            write_temp_config(project_root)
            db_path = init_database(project_root)
            with sqlite3.connect(db_path) as connection:
                insert_sample(connection, "sample_test", ["example.com"])
                insert_discovered(connection, "example.com", "https://example.com", "https://example.com")
                connection.commit()

            with patch(
                "ai_ecosystem.acquisition.run_acquisition.ThreadPoolExecutor.submit",
                side_effect=RuntimeError("submission failed"),
            ):
                with self.assertRaises(RuntimeError):
                    run_quietly(
                        sample_id="sample_test",
                        fetch_scope="discovered",
                        max_pages=1,
                        project_root=project_root,
                    )

            with sqlite3.connect(db_path) as connection:
                row = connection.execute(
                    """
                    SELECT completed_at, pages_attempted, pages_fetched, pages_failed, success_rate
                    FROM acquisition_runs
                    """
                ).fetchone()

            self.assertIsNotNone(row[0])
            self.assertEqual(row[1], 0)
            self.assertEqual(row[2], 0)
            self.assertEqual(row[3], 0)
            self.assertEqual(row[4], 0.0)


if __name__ == "__main__":
    unittest.main()
