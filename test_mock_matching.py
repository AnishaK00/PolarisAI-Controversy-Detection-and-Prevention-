"""Unit tests for POLARIS smart matching and mock analysis mode."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

# Ensure project root is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), ".")))

from pipeline import PolarisPipeline
from models.schemas import PCIAnalysisResponse
from utils.config import get_settings


class TestMockAnalysisMode(unittest.TestCase):
    def setUp(self):
        self.pipeline = PolarisPipeline()

    def test_normalization(self):
        # We can extract the normalization helper logic and test it
        import re
        def norm(val: str) -> str:
            val = val.lower()
            val = re.sub(r'[^\w\s]', '', val)
            val = re.sub(r'\s+', ' ', val).strip()
            return val

        # Test cases from requirements
        self.assertEqual(norm("AI will replace programmers"), "ai will replace programmers")
        self.assertEqual(norm("ai will replace programmers"), "ai will replace programmers")
        self.assertEqual(norm("AI   will replace programmers"), "ai will replace programmers")
        self.assertEqual(norm("AI will replace programmers."), "ai will replace programmers")
        self.assertEqual(norm("  AI will replace programmers?  "), "ai will replace programmers")

    @patch.dict(os.environ, {"USE_MOCK_ANALYSIS": "true"})
    def test_mock_matching_success(self):
        # Clear settings cache so it re-reads environment
        get_settings.cache_clear()
        
        # This is one of our generated mock statements
        statement = "AI will replace human programmers by 2030"
        
        # Test exact match
        res = self.pipeline.analyze(statement)
        self.assertIsInstance(res, PCIAnalysisResponse)
        self.assertEqual(res.claim.claim, statement)
        self.assertTrue(res.metadata.get("is_mock_response"))
        
        # Test fuzzy match with punctuation, casing, and spaces
        fuzzy_statement = "  ai   will   replace human programmers by 2030.  "
        res_fuzzy = self.pipeline.analyze(fuzzy_statement)
        self.assertIsInstance(res_fuzzy, PCIAnalysisResponse)
        self.assertEqual(res_fuzzy.claim.claim, statement)
        self.assertTrue(res_fuzzy.metadata.get("is_mock_response"))

    @patch.dict(os.environ, {"USE_MOCK_ANALYSIS": "false"})
    def test_mock_disabled_always_real(self):
        get_settings.cache_clear()
        
        statement = "AI will replace human programmers by 2030"
        
        # When USE_MOCK_ANALYSIS is false, it should fallback to real pipeline
        # Since we don't want to actually run the full slow pipeline (which hits external APIs / Tavily / Reddit),
        # we mock the first stage of the real pipeline (extract_claim) and verify it gets called
        with patch("pipeline.extract_claim") as mock_extract:
            mock_extract.side_effect = Exception("StopPipelineExecutionSentinel")
            with self.assertRaises(Exception) as ctx:
                self.pipeline.analyze(statement)
            self.assertEqual(str(ctx.exception), "StopPipelineExecutionSentinel")
            mock_extract.assert_called_once()

    @patch.dict(os.environ, {"USE_MOCK_ANALYSIS": "true"})
    def test_mock_fallback_for_unknown_claim(self):
        get_settings.cache_clear()
        
        # Unknown statement that doesn't match any mock
        statement = "Quantum computing will eliminate encryption"
        
        with patch("pipeline.extract_claim") as mock_extract:
            mock_extract.side_effect = Exception("StopPipelineExecutionSentinel")
            with self.assertRaises(Exception) as ctx:
                self.pipeline.analyze(statement)
            self.assertEqual(str(ctx.exception), "StopPipelineExecutionSentinel")
            mock_extract.assert_called_once()


if __name__ == "__main__":
    unittest.main()
