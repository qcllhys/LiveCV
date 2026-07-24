from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from livecv.interview.runtime import InterviewRuntimeConfig, InterviewRuntimeStore


class InterviewRuntimeStoreTest(unittest.TestCase):
    def test_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = InterviewRuntimeStore(Path(directory))
            config = InterviewRuntimeConfig(
                mode="human_interviewer",
                base_url="http://interview-engine:3001",
                candidate_id="candidate-1",
                candidate_session_id="session-1",
                candidate_name="张三",
                rag_grounding=True,
            )

            store.write(config)

            self.assertEqual(store.read(), config)
            self.assertTrue(store.read().candidate_mode_ready)

    def test_invalid_json_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = InterviewRuntimeStore(Path(directory))
            store.directory.mkdir(parents=True)
            store.path.write_text("{broken", encoding="utf-8")

            config = store.read()

            self.assertEqual(config.mode, "assistant")
            self.assertFalse(config.candidate_mode_ready)

    def test_write_is_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = InterviewRuntimeStore(Path(directory))
            store.write(InterviewRuntimeConfig(candidate_id="candidate-1"))

            payload = json.loads(store.path.read_text(encoding="utf-8"))

            self.assertEqual(payload["candidate_id"], "candidate-1")
            self.assertFalse(store.path.with_suffix(".tmp").exists())

    def test_unimplemented_mode_falls_back_to_assistant(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = InterviewRuntimeStore(Path(directory))
            store.directory.mkdir(parents=True)
            store.path.write_text('{"mode":"ai_interviewer"}', encoding="utf-8")

            self.assertEqual(store.read().mode, "assistant")


if __name__ == "__main__":
    unittest.main()
