"""Offline test of the linking rules. Run with pytest, or: python tests/test_link.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import link_8k                                            # noqa: E402


def test_linking_rules():
    link_8k.selftest()


if __name__ == "__main__":
    test_linking_rules()
