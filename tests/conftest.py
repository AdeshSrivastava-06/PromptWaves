"""Pytest configuration: isolate all test runs to a temporary database and Chroma directory."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

import core.config as cfg
import core.db as db_mod
import core.retrieval as ret_mod


@pytest.fixture(scope="session", autouse=True)
def isolated_test_storage(tmp_path_factory: pytest.TempPathFactory):
    tmp_dir = tmp_path_factory.mktemp("promptwaves_test_db")
    tmp_db = tmp_dir / "research.db"
    tmp_chroma = tmp_dir / "chroma"

    src_db = Path(cfg.DB_PATH)
    if src_db.exists():
        shutil.copy2(src_db, tmp_db)

    cfg.DB_PATH = tmp_db
    db_mod.DB_PATH = tmp_db
    cfg.CHROMA_DIR = tmp_chroma
    ret_mod.CHROMA_DIR = tmp_chroma
    db_mod.init_db(tmp_db)
    yield tmp_db
