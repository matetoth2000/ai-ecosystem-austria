"""Offline Mac verification. Run from the checkout with the project Python."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
ENTRY_POINTS = (
    "ai_ecosystem.registration.build_acquisition_pool",
    "ai_ecosystem.discovery.homepage_discovery",
    "ai_ecosystem.acquisition.run_acquisition",
    "ai_ecosystem.extraction.run_extraction",
    "ai_ecosystem.company_scoring.score_company_sample",
    "ai_ecosystem.profiling.run_company_profile_batch",
)

# The kernel applies these rules to the check and its descendants. Only the
# temporary working directory may receive writes, including SQLite sidecars.
PROFILE = """(version 1)
(allow default)
(deny network*)
(deny file-write*)
(allow file-write* (subpath (param "WORK")))
(allow file-write-data (literal "/dev/null"))
"""
BOOTSTRAP = """
import os, sys
from pathlib import Path
root = Path.cwd().resolve()
sys.path[:0] = [str(root / 'src'), str(root)]
from ai_ecosystem.db.init_db import find_project_root, resolve_database_path
if find_project_root() != root or resolve_database_path(root) != root / 'db/ai_ecosystem.sqlite':
    raise RuntimeError("Verification resolved a project or database outside the disposable checkout")
"""


def confined(work, project, script, *args):
    """Run trusted verification code with a disposable default project and database."""
    child_env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL") if key in os.environ}
    child_env.update(HOME=str(work), TMPDIR=str(work / "tmp"), MPLCONFIGDIR=str(work / "mpl"),
                     TIKTOKEN_CACHE_DIR=str(project / ".cache/tiktoken"), PYTHONHASHSEED="0",
                     PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(["/usr/bin/sandbox-exec", "-D", f"WORK={work}", "-p", PROFILE,
                    sys.executable, "-B", "-s", "-c", BOOTSTRAP + "\n" + script, *map(str, args)],
                   cwd=project, env=child_env, check=True)


def check_cli(work, project, module, *args):
    if module not in ENTRY_POINTS:
        raise ValueError(f"Outside the production CLI allowlist: {module}")
    confined(work, project, """
import importlib
module = importlib.import_module(sys.argv[1])
if not Path(module.__file__).resolve().is_relative_to(root / 'src'):
    raise RuntimeError(f"CLI imported outside isolated project: {module.__file__}")
sys.argv = sys.argv[1:]
module.main()
""", module, *args)


@contextmanager
def isolated_project(*, studies=False):
    if sys.platform != "darwin":
        raise RuntimeError("This verification guard requires macOS sandbox-exec")
    with tempfile.TemporaryDirectory(prefix="pipeline-check-") as directory:
        base = Path(directory).resolve()
        work = base / "work"
        project = work / "project"
        for path in (work / "tmp", project / "db"):
            path.mkdir(parents=True)
        ignore = shutil.ignore_patterns("__pycache__", ".DS_Store", "*.pyc")
        shutil.copytree(ROOT / "src/ai_ecosystem", project / "src/ai_ecosystem", ignore=ignore)
        shutil.copytree(ROOT / "config", project / "config", symlinks=True,
                        ignore=shutil.ignore_patterns("config.yaml", "__pycache__", ".DS_Store"))
        if studies:
            for name in ("research", "tests", "docs"):
                shutil.copytree(ROOT / name, project / name, ignore=ignore)
            shutil.copyfile(ROOT / "pyproject.toml", project / "pyproject.toml")
        # Private inputs are visible read-only under the child kernel policy.
        # Registration and other stages always have their own output directories.
        private = Path("data/interim/calibration")
        references = ["company_modeling_datasets", "company_score_analysis"]
        if studies:
            references += ["ai_profile_validation_batch_v2_final", "company_model_experiments",
                           "company_scores", "ai_profile_overlap_review_v1", "ai_profile_validation_failure_review_v3",
                           "ai_profile_validation_failure_review_v4", "ai_profile_validation_failure_review_v5", "acquisition_pools"]
        for relative in [Path(".cache/tiktoken"), Path("data/interim/production_models"),
                         *(private / name for name in references)]:
            link = project / relative
            link.parent.mkdir(exist_ok=True, parents=True)
            link.symlink_to(ROOT / relative, target_is_directory=True)
        # Verification always uses its own explicit default database, even if a
        # user's real config contains an absolute database path.
        import yaml
        config = yaml.safe_load((ROOT / "config/config.yaml").read_bytes())
        config["database"]["path"] = "db/ai_ecosystem.sqlite"
        (project / "config/config.yaml").write_text(yaml.safe_dump(config), encoding="utf-8")
        (project / "db/ai_ecosystem.sqlite").touch()
        yield work, project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=("help", "suite"))
    args = parser.parse_args()
    with isolated_project(studies=args.check == "suite") as (work, project):
        if args.check == "help":
            for module in ENTRY_POINTS:
                check_cli(work, project, module, "--help")
        else:
            confined(work, project, """
import unittest
result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.discover("tests"))
print(f"Tests run={result.testsRun} failures={len(result.failures)} errors={len(result.errors)} skipped={result.skipped}")
sys.exit(0 if result.wasSuccessful() else 1)
""")


if __name__ == "__main__":
    main()
