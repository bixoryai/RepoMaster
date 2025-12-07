#!/usr/bin/env python3
"""
Test script for repository extraction function
"""
import sys
import os

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from frontend.call_agent import extract_repository_from_message

def test_repository_extraction():
    """Test various repository extraction scenarios"""

    test_cases = [
        # Test case 1: Full GitHub URL
        {
            "input": "Can you analyze the repository https://github.com/pytorch/pytorch for me?",
            "expected": "https://github.com/pytorch/pytorch",
            "description": "Full GitHub URL"
        },
        # Test case 2: GitHub shorthand
        {
            "input": "Please check out facebook/react and tell me about it",
            "expected": "https://github.com/facebook/react",
            "description": "GitHub shorthand (owner/repo)"
        },
        # Test case 3: No repository
        {
            "input": "What is machine learning?",
            "expected": None,
            "description": "No repository mentioned"
        },
        # Test case 4: Multiple URLs (should get first one)
        {
            "input": "Compare https://github.com/pytorch/pytorch and https://github.com/tensorflow/tensorflow",
            "expected": "https://github.com/pytorch/pytorch",
            "description": "Multiple GitHub URLs"
        },
        # Test case 5: HTTP URL
        {
            "input": "Analyze http://github.com/openai/whisper",
            "expected": "http://github.com/openai/whisper",
            "description": "HTTP GitHub URL"
        },
    ]

    print("=" * 80)
    print("Testing Repository Extraction Function")
    print("=" * 80)
    print()

    passed = 0
    failed = 0

    for i, test in enumerate(test_cases, 1):
        input_msg = test["input"]
        expected = test["expected"]
        description = test["description"]

        result = extract_repository_from_message(input_msg)

        success = result == expected
        status = "✓ PASS" if success else "✗ FAIL"

        print(f"Test {i}: {description}")
        print(f"  Input: {input_msg}")
        print(f"  Expected: {expected}")
        print(f"  Got: {result}")
        print(f"  Status: {status}")
        print()

        if success:
            passed += 1
        else:
            failed += 1

    print("=" * 80)
    print(f"Results: {passed} passed, {failed} failed out of {len(test_cases)} tests")
    print("=" * 80)

    return failed == 0

if __name__ == "__main__":
    success = test_repository_extraction()
    sys.exit(0 if success else 1)
